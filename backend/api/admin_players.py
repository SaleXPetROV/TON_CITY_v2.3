"""Admin: a player's businesses, resources and withdrawals."""
import uuid
from typing import Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from business_config import RESOURCE_TYPES, MIN_PRICE_TON
from core.helpers import resolve_owner_keys, owner_businesses_query, nz_or
from api.access import get_admin_user
from api.base import db, logger, manager
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


# User resource management
class UserResourcesUpdate(BaseModel):
    resources: dict

@admin_router.post("/users/{user_id}/resources")
async def update_user_resources(user_id: str, data: UserResourcesUpdate, admin: User = Depends(get_admin_user)):
    """Retired (ТЗ M3): an absolute ``$set`` of the warehouse erased concurrent ticks and
    bypassed 2FA, the journal and the second admin. Resource changes go through
    ``POST /admin/adjustments/{player_id}`` (core.adjustments: ``$inc`` delta with guard,
    before/delta/after journal, operator + approver). Nothing is changed here."""
    raise HTTPException(410, "use_admin_adjustment")


# ==================== ADMIN: PLAYER BUSINESS / RESOURCE / WITHDRAW MANAGEMENT ====================

async def _admin_find_player(player_id: str):
    """Helper: look up a player by id, wallet, username or email."""
    return await db.users.find_one(
        {"$or": [
            {"id": player_id},
            {"wallet_address": player_id},
            {"username": player_id},
            {"email": player_id},
        ]},
        {"_id": 0},
    )


@admin_router.delete("/players/{player_id}/business/{business_id}")
async def admin_delete_player_business(
    player_id: str,
    business_id: str,
    admin: User = Depends(get_admin_user),
):
    """Delete a player's business with FULL cascade cleanup.

    Side-effects:
      • Removes the business doc.
      • FREES the plot entirely — owner is cleared, plot becomes available again
        on the map. No refund (admin action is moderation, not a sale).
      • Pulls the plot id from `user.plots_owned`.
      • Cancels every contract / tender_contract where this business is a party.
      • Cancels active market listings attributed to this business (and refunds
        the listed resource units back to the seller's `resources` bucket — these
        are the seller's own goods that were just sitting in escrow).
      • Removes pending build_orders for the plot.
      • Unlinks `patron_id` (and `contract_buff`) from any vassal business that
        pointed at the deleted one.
      • Pulls the business id from the user's `businesses_owned`.

    Money is NOT refunded.
    """
    user = await _admin_find_player(player_id)
    if not user:
        raise HTTPException(status_code=404, detail="Player not found")
    uid = user.get("id") or user.get("wallet_address")

    # Match the business against ALL of the user's identifiers.
    owner_keys = await resolve_owner_keys(db, uid)
    biz = await db.businesses.find_one(
        {"id": business_id, **owner_businesses_query(owner_keys)},
        {"_id": 0},
    )
    if not biz:
        raise HTTPException(status_code=404, detail="Business not found for this player")

    plot_id = biz.get("plot_id")

    from core.tender_escrow import cancel_for_business
    tender_count = await cancel_for_business(db, business_id)
    from core.lot_returns import cancel
    listings_cancelled = 0
    async for lot in db.market_listings.find({"attributed_business_id": business_id, "status": "active"}, {"id": 1}):
        _, fresh = await cancel(db, lot["id"], admin.id, reason="admin_business_delete", business=business_id)
        listings_cancelled += int(fresh)
    # 1) Remove the business itself
    await db.businesses.delete_one({"id": business_id})

    # 2) Free the plot completely (owner cleared, available again, no business).
    #    Reset EVERY occupancy field, including the denormalised ones some map
    #    renderers read directly off the plot (is_occupied / owner_id /
    #    business_type / building) — otherwise the plot stays visually occupied
    #    and locked on the map even though the business doc is gone.
    plot_update = {"$set": {
        "business_id": None,
        "business": None,
        "building": None,
        "business_type": None,
        "owner": None,
        "owner_id": None,
        "owner_username": None,
        "owner_avatar": None,
        "is_occupied": False,
        "is_available": True,
        "is_rented": False,
        "renter": None,
        "rent_price": None,
        "is_empty": True,
    }}
    plots_touched = 0
    plot_ids_to_pull: list = []
    if plot_id:
        r = await db.plots.update_one({"id": plot_id}, plot_update)
        plots_touched = r.modified_count
        plot_ids_to_pull.append(plot_id)
    # Defence-in-depth: any plot that still points at this business by id
    async for p in db.plots.find({"business_id": business_id}, {"_id": 0, "id": 1}):
        if p.get("id") and p["id"] not in plot_ids_to_pull:
            plot_ids_to_pull.append(p["id"])
    if plot_ids_to_pull:
        r2 = await db.plots.update_many({"id": {"$in": plot_ids_to_pull}}, plot_update)
        plots_touched = max(plots_touched, r2.modified_count)

    # 3) Cancel legacy patronage contracts where this biz is patron OR vassal
    legacy_contracts = await db.contracts.update_many(
        {
            "status": {"$in": ["active", "proposed", "pending"]},
            "$or": [
                {"patron_business_id": business_id},
                {"vassal_business_id": business_id},
            ],
        },
        {"$set": {"status": "broken_by_admin", "broken_at": datetime.now(timezone.utc).isoformat()}},
    )

    # 5b) Also cancel any LAND/BUSINESS-sale listings (db.land_listings) where
    # this business is the subject. Without this the listing stays "active"
    # and the on_sale business keeps phantom-counting toward the user's cap.
    land_listings_cancelled = await db.land_listings.update_many(
        {
            "status": "active",
            "$or": [
                {"business_id": business_id},
                {"business.id": business_id},
            ],
        },
        {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat(), "cancelled_reason": "admin_business_delete"}},
    )

    # 5c) And just in case the original /sell flow stored the business id on
    # the listing root, drop those too.
    await db.land_listings.delete_many({"business_id_orphan_marker": business_id})

    # 6) Remove pending build orders for this plot
    build_orders_removed = 0
    if plot_id:
        r = await db.build_orders.delete_many({"plot_id": plot_id, "status": "pending"})
        build_orders_removed = r.deleted_count

    # 7) Unlink patron_id from vassal businesses that pointed at this one
    vassals_unlinked = await db.businesses.update_many(
        {"patron_id": business_id},
        {"$unset": {"patron_id": "", "contract_buff": "", "contract_id": ""}},
    )

    # 8) Pull from user.businesses_owned AND user.plots_owned
    user_updates: dict = {"businesses_owned": business_id}
    if plot_ids_to_pull:
        user_updates["plots_owned"] = {"$in": plot_ids_to_pull}
    await db.users.update_one(
        {"id": user["id"]},
        {"$pull": user_updates},
    )

    # 9) Live map refresh — broadcast that each freed plot is now empty so open
    #    clients update the Konva grid immediately without a server restart.
    try:
        async for fp in db.plots.find(
            {"id": {"$in": plot_ids_to_pull}} if plot_ids_to_pull else {"id": None},
            {"_id": 0, "id": 1, "x": 1, "y": 1},
        ):
            await manager.broadcast({
                "type": "cell_update",
                "cell": {
                    "id": fp.get("id"),
                    "x": fp.get("x"),
                    "y": fp.get("y"),
                    "business_id": None,
                    "business_type": None,
                    "building": None,
                    "owner": None,
                    "owner_id": None,
                    "is_occupied": False,
                    "is_available": True,
                    "is_empty": True,
                },
            })
            await manager.broadcast({
                "type": "plot_freed",
                "plot_id": fp.get("id"),
                "x": fp.get("x"),
                "y": fp.get("y"),
                "business_id": business_id,
            })
    except Exception as e:
        logger.warning(f"admin business delete: map broadcast failed: {e}")

    await db.admin_logs.insert_one({
        "action": "player_business_delete",
        "player_id": uid,
        "business_id": business_id,
        "business_type": biz.get("business_type"),
        "plot_id": plot_id,
        "plot_freed": bool(plot_ids_to_pull),
        "cascade": {
            "plots_touched": plots_touched,
            "legacy_contracts_broken": legacy_contracts.modified_count,
            "tender_contracts_broken": tender_count,
            "listings_cancelled": listings_cancelled,
            "build_orders_removed": build_orders_removed,
            "vassals_unlinked": vassals_unlinked.modified_count,
        },
        "admin": admin.username or admin.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    return {
        "status": "deleted",
        "business_id": business_id,
        "plot_freed": bool(plot_ids_to_pull),
        "cascade": {
            "plots_touched": plots_touched,
            "legacy_contracts_broken": legacy_contracts.modified_count,
            "tender_contracts_broken": tender_count,
            "listings_cancelled": listings_cancelled,
            "build_orders_removed": build_orders_removed,
            "vassals_unlinked": vassals_unlinked.modified_count,
        },
    }


class AdminBusinessUpdate(BaseModel):
    level: Optional[int] = None
    durability: Optional[float] = None
    is_active: Optional[bool] = None


@admin_router.post("/players/{player_id}/business/{business_id}/update")
async def admin_update_player_business(
    player_id: str,
    business_id: str,
    data: AdminBusinessUpdate,
    admin: User = Depends(get_admin_user),
):
    """Update level / durability / activity of a player's business."""
    user = await _admin_find_player(player_id)
    if not user:
        raise HTTPException(status_code=404, detail="Player not found")
    uid = user.get("id") or user.get("wallet_address")

    biz = await db.businesses.find_one(
        {"id": business_id, "$or": nz_or([{"owner": uid}, {"owner": user.get("wallet_address")}])},
        {"_id": 0},
    )
    if not biz:
        raise HTTPException(status_code=404, detail="Business not found for this player")

    update_data = {}
    if data.level is not None:
        update_data["level"] = max(1, int(data.level))
    if data.durability is not None:
        update_data["durability"] = max(0.0, min(100.0, float(data.durability)))
    if data.is_active is not None:
        update_data["is_active"] = bool(data.is_active)

    if not update_data:
        raise HTTPException(status_code=400, detail="No valid fields to update")

    update_data["admin_modified_at"] = datetime.now(timezone.utc).isoformat()
    update_data["admin_modified_by"] = admin.username or admin.email

    await db.businesses.update_one({"id": business_id}, {"$set": update_data})
    await db.admin_logs.insert_one({
        "action": "player_business_update",
        "player_id": uid,
        "business_id": business_id,
        "changes": update_data,
        "admin": admin.username or admin.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    return {"status": "updated", "changes": update_data}


class AdminResourcesUpdate(BaseModel):
    resources: dict


@admin_router.post("/players/{player_id}/resources")
async def admin_update_player_resources(
    player_id: str,
    data: AdminResourcesUpdate,
    admin: User = Depends(get_admin_user),
):
    raise HTTPException(410,"use_admin_adjustment")


class AdminBlockWithdraw(BaseModel):
    hours: int = 24
    reason: Optional[str] = ""


@admin_router.post("/players/{player_id}/block-withdrawal")
async def admin_block_player_withdrawal(
    player_id: str,
    data: AdminBlockWithdraw,
    admin: User = Depends(get_admin_user),
):
    """Block user's withdrawals for N hours. Frontend will show 'обратитесь в поддержку'."""
    user = await _admin_find_player(player_id)
    if not user:
        raise HTTPException(status_code=404, detail="Player not found")
    hours = max(1, int(data.hours or 24))
    until = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "withdrawal_blocked_until": until,
            "withdraw_lock_until": until,
            "withdrawal_block_reason": data.reason or "Admin block",
        }},
    )
    await db.admin_logs.insert_one({
        "action": "player_block_withdrawal",
        "player_id": user["id"],
        "until": until,
        "reason": data.reason,
        "admin": admin.username or admin.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    return {"status": "blocked", "until": until}


@admin_router.post("/players/{player_id}/unblock-withdrawal")
async def admin_unblock_player_withdrawal(
    player_id: str,
    admin: User = Depends(get_admin_user),
):
    """Unblock user's withdrawals."""
    user = await _admin_find_player(player_id)
    if not user:
        raise HTTPException(status_code=404, detail="Player not found")
    await db.users.update_one(
        {"id": user["id"]},
        {"$unset": {
            "withdrawal_blocked_until": "",
            "withdraw_lock_until": "",
            "withdrawal_block_reason": "",
        }},
    )
    await db.admin_logs.insert_one({
        "action": "player_unblock_withdrawal",
        "player_id": user["id"],
        "admin": admin.username or admin.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    return {"status": "unblocked"}


@admin_router.get("/market/prices")
async def admin_get_market_prices(admin: User = Depends(get_admin_user)):
    """Get all resource prices for admin management — always returns full RESOURCE_TYPES list."""
    prices_doc = await db.market_prices.find_one({"type": "current"})
    stored_prices = prices_doc.get("prices", {}) if prices_doc else {}

    enriched = {}
    # Iterate over ALL RESOURCE_TYPES (21+) so admin sees the full list, not only what's stored.
    for resource, meta in RESOURCE_TYPES.items():
        # Skip system-level "ton" pseudo-resource if present
        if resource == "ton":
            continue
        price = stored_prices.get(resource, meta.get("base_price", 0.01))
        enriched[resource] = {
            "current_price": price,
            "base_price": meta.get("base_price", 0.01),
            "name_ru": meta.get("name_ru", resource),
            "icon": meta.get("icon", "📦"),
            "tier": meta.get("tier", 0),
            "min_price": MIN_PRICE_TON,
        }

    return {"prices": enriched}


@admin_router.post("/market/prices/update")
async def admin_update_prices(price_updates: dict, admin: User = Depends(get_admin_user)):
    """Admin manually set resource prices"""
    prices_doc = await db.market_prices.find_one({"type": "current"})
    prices = prices_doc.get("prices", {}) if prices_doc else {}
    
    for resource, new_price in price_updates.items():
        if resource in RESOURCE_TYPES:
            prices[resource] = max(MIN_PRICE_TON, float(new_price))
    
    await db.market_prices.update_one(
        {"type": "current"},
        {"$set": {"prices": prices, "updated_at": datetime.now(timezone.utc).isoformat(), "admin_override": True}},
        upsert=True
    )
    
    await db.admin_logs.insert_one({
        "action": "price_update",
        "changes": price_updates,
        "admin": admin.username or admin.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    
    return {"status": "prices_updated", "prices": prices}


@admin_router.post("/market/stabilize")
async def admin_stabilize_market(resource: str, target_price: float, admin: User = Depends(get_admin_user)):
    """Deploy NPC stabilizer bot for a resource"""
    if resource not in RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail="Invalid resource")
    
    target_price = max(MIN_PRICE_TON, target_price)
    
    # Create stabilizer bot order
    bot_order = {
        "id": str(uuid.uuid4()),
        "type": "sell",
        "resource": resource,
        "amount": 1000,
        "price_per_unit": target_price * 1.02,  # Slightly above target
        "seller": "NPC_STABILIZER",
        "seller_name": "GRAM-City Market",
        "is_npc": True,
        "status": "open",
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=40)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    
    await db.market_orders.insert_one(bot_order)
    
    return {
        "status": "stabilizer_deployed",
        "resource": resource,
        "target_price": target_price,
        "sell_price": target_price * 1.02,
        "expires_in_minutes": 40,
    }


@admin_router.post("/market/bot-listing")
async def admin_bot_listing(data: dict, admin: User = Depends(get_admin_user)):
    """Admin bot: list resource for sale at specified price and amount"""
    resource = data.get("resource_type")
    amount = int(data.get("amount", 100))
    price = float(data.get("price_per_unit", 0))
    # Input is in $CITY from admin panel; convert to TON for storage (same as user listings)
    price_ton = price / 1000 if price > 0 else 0
    
    if resource not in RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail="Invalid resource type")
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be > 0")
    
    # Default price from RESOURCE_TYPES if not specified (in $CITY → convert to TON)
    if price_ton <= 0:
        price_ton = RESOURCE_TYPES[resource]["base_price"] / 1000
    
    # Pick a random plausible nickname so the lot looks like a regular player's
    # (admin requirement: ordinary users should NOT see "GRAM-City Bot").
    from core.admin_market_names import pick_admin_market_nick
    public_nick = pick_admin_market_nick()
    listing_id = str(uuid.uuid4())
    listing = {
        "id": listing_id,
        "resource_type": resource,
        "amount": amount,
        "price_per_unit": price_ton,  # stored in TON (like regular user listings)
        "seller_id": "BOT_ADMIN",
        "seller_username": public_nick,
        "seller_email": "bot@toncity.com",
        "is_bot": True,            # internal flag (admin filter / cleanup)
        "is_admin_listing": True,  # alias for clarity
        "admin_nick": public_nick, # remembered for admin panel display
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    
    await db.market_listings.insert_one(listing)
    
    meta = RESOURCE_TYPES.get(resource, {})
    return {
        "status": "listed",
        "listing_id": listing_id,
        "resource": resource,
        "resource_name": meta.get("name_ru", resource),
        "icon": meta.get("icon", "📦"),
        "amount": amount,
        "price_per_unit": round(price_ton * 1000, 2),  # return in $CITY for UI display
    }


@admin_router.get("/market/bot-listings")
async def admin_get_bot_listings(admin: User = Depends(get_admin_user)):
    """Get all active bot listings"""
    listings = await db.market_listings.find(
        {"is_bot": True, "status": "active"},
        {"_id": 0}
    ).to_list(100)
    return {"listings": listings}


@admin_router.delete("/market/bot-listing/{listing_id}")
async def admin_delete_bot_listing(listing_id: str, admin: User = Depends(get_admin_user)):
    """Remove a bot listing"""
    result = await db.market_listings.update_one(
        {"id": listing_id, "is_bot": True},
        {"$set": {"status": "cancelled"}}
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Bot listing not found")
    return {"status": "removed", "listing_id": listing_id}
