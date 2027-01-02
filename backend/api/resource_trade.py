"""Putting resources on sale, editing and removing a lot."""
import uuid
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

import quests as quest_engine
import market_maker
from core import market_commit
from business_config import BUSINESSES
from game_systems import resolve_business_buff
from core.helpers import resolve_owner_keys, owner_businesses_query, get_businesses_query
from core.credit_repayment import estimate_credit_deduction
from api.access import get_current_user
from api.base import _trade_db, db, logger, resolve_business_config
from api.catalog import bump_daily_trade, get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== TRADE OPERATIONS (COOPERATION) ====================

@api_router.get("/my/trade-operations")
async def get_my_trade_operations(current_user: User = Depends(get_current_user)):
    """Get user's trade operations history + shared warehouse info"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        return {"operations": {"bought": {}, "sold": {}}, "warehouse": {"capacity": 0, "used": 0, "items": {}}}
    
    user = ui["user"]
    user_id = user.get("id", str(user.get("_id")))
    
    # Get all businesses to calculate shared warehouse
    businesses = await db.businesses.find(
        get_businesses_query(ui["ids"]),
        {"_id": 0}
    ).to_list(100)
    
    # Calculate shared warehouse
    total_capacity = 0
    total_used = 0
    all_items = {}
    
    # ONE warehouse rule (core/warehouse.py): the player's real stock + active listings
    from core import warehouse as _wh
    _w = await _wh.user_warehouse(db, user, businesses=businesses)
    total_capacity, total_used = int(_w["capacity"]), int(_w["used"])
    all_items = {k: int(float(v)) for k, v in (user.get("resources") or {}).items() if float(v or 0) >= 1}
    
    # Get purchase/sale transactions
    user_ids_list = list(ui["ids"])
    
    bought = {}
    sold = {}
    
    # Purchases (buyer)
    buy_txs = await db.transactions.find(
        {"tx_type": "market_purchase", "$or": [{"from_address": {"$in": user_ids_list}}, {"buyer_id": {"$in": user_ids_list}}]},
        {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    
    for tx in buy_txs:
        rt = tx.get("resource_type", "unknown")
        bought[rt] = bought.get(rt, 0) + int(tx.get("resource_amount", 0))
    
    # Sales (seller)
    sell_txs = await db.transactions.find(
        {"tx_type": "market_purchase", "$or": [{"to_address": {"$in": user_ids_list}}, {"seller_id": {"$in": user_ids_list}}]},
        {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    
    for tx in sell_txs:
        rt = tx.get("resource_type", "unknown")
        sold[rt] = sold.get(rt, 0) + int(tx.get("resource_amount", 0))
    
    # Also count from market listings
    sold_listings = await db.market_listings.find(
        {"seller_id": {"$in": user_ids_list}, "status": "sold"},
        {"_id": 0}
    ).to_list(200)
    
    for listing in sold_listings:
        rt = listing.get("resource_type", "unknown")
        # Only count if not already counted in transactions
        if rt not in sold:
            sold[rt] = 0
    
    # Calculate overflow
    overflow = max(0, total_used - total_capacity)
    # the daily spoilage at 21:00 MSK (warehouse_spoilage.py): −10 % of what fits, −20 % of the overflow
    import warehouse_spoilage as _wsp
    _wcfg = await _wsp.get_settings(db)
    _within = max(0, total_used - overflow)
    spoilage_per_day = (int(_within * float(_wcfg["in_pct"]) / 100 + overflow * float(_wcfg["over_pct"]) / 100)
                        if total_used > 0 else 0)
    
    return {
        "operations": {
            "bought": bought,
            "sold": sold,
        },
        "warehouse": {
            "capacity": total_capacity,
            "used": total_used,
            "items": all_items,
            "overflow": overflow,
            "spoilage_per_day": spoilage_per_day,
            "is_overflowing": overflow > 0,
        }
    }


class ResourceListingRequest(BaseModel):
    resource_type: str
    amount: int  # Must be integer
    price_per_unit: float


NO_BUSINESS_LOT_CAP = 30   # a player without a (non-tutorial) business: at most this many units in one lot


@api_router.post("/market/list-resource")
async def list_resource_for_sale(data: ResourceListingRequest, current_user: User = Depends(get_current_user)):
    """Выставить ресурсы на продажу (из ресурсов пользователя)"""
    return await _list_resource(data, current_user)


async def _list_resource(data: ResourceListingRequest, current_user: User, instant: bool = False):
    """instant (only the spot order book passes it, never a request): the goods meet a waiting buyer right now, so the
    lot takes no slot; it stays in the status «matching», unseen by the others, and the caller closes it."""
    db = _trade_db()
    # Tutorial-reward variants (`<res>_tutorial`) are never sellable.
    if isinstance(data.resource_type, str) and data.resource_type.endswith("_tutorial"):
        raise HTTPException(
            status_code=400,
            detail="Этот ресурс получен за обучение и не подлежит продаже",
        )

    # Validate integer amount
    amount = int(data.amount)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Количество должно быть больше 0")
    
    # Tier 1 is sold per unit, a lot from TIER1_MIN_LOT units (no 1-unit dust lots)
    if market_maker.is_tier1(data.resource_type) and amount < market_maker.TIER1_MIN_LOT:
        raise HTTPException(status_code=400, detail=await _lot_text("tens", {"language": getattr(current_user, "language", None)}, n=market_maker.TIER1_MIN_LOT))

    # Note: T3 resources are tradable (v2.3). The only unit that cannot be
    # sold is the tutorial-reward one, which lives under `<res>_tutorial` and
    # is filtered out at the top of this handler.

    # Validate price. 9 decimals: a tier-1 price is typed per unit with cents (2.80 $CITY = 0.0028 TON per unit) and
    # older clients sent per-10 prices with cents (28.047 / 10 = 0.0028047) — 6 decimals would round those UP.
    price = round(data.price_per_unit, 9)
    if price < 0.0001:
        raise HTTPException(status_code=400, detail="Слишком низкая цена")
    
    # Get user
    ui = await get_user_identifiers(current_user)
    user = ui["user"]
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    # No-business players CAN sell resources (v2.3): T3 tutorial-reward lives
    # in a separate `<res>_tutorial` slot and is not counted here, so the
    # sellable pool is naturally the non-tutorial stock.

    user_id = user.get("id", str(user.get("_id")))

    # Level-0 (free business) sellers set their own price like everybody (owner, 15 Nov 2026).

    # V4: Slot limit = real-business count + trade_attache bonus. Tutorial
    # businesses excluded (they are not real). No-business players get 1 slot.
    _list_create_keys = await resolve_owner_keys(db, user_id)
    _list_create_query = owner_businesses_query(_list_create_keys)
    user_businesses = await db.businesses.find(
        _list_create_query,
        {"_id": 0, "id": 1, "patron_id": 1, "contract_id": 1, "contract_buff": 1, "tutorial": 1},
    ).to_list(100)
    real_businesses = [b for b in user_businesses if not b.get("tutorial")]
    business_count = len(real_businesses)
    # no business → at most NO_BUSINESS_LOT_CAP (30) units in one lot
    if business_count == 0 and amount > NO_BUSINESS_LOT_CAP:
        raise HTTPException(status_code=400, detail=await _lot_text("no_business_cap", user, n=NO_BUSINESS_LOT_CAP))
    trade_attache_bonus = 0
    for biz in real_businesses:
        contract_doc = None
        if biz.get("contract_id"):
            contract_doc = await db.contracts.find_one(
                {"id": biz["contract_id"], "status": "active"}, {"_id": 0}
            )
        patron_doc = None
        if biz.get("patron_id"):
            patron_doc = await db.businesses.find_one({"id": biz["patron_id"]}, {"_id": 0})
        buff = resolve_business_buff(biz, contract_doc, patron_doc)
        if buff and buff.get("id") == "trade_attache":
            trade_attache_bonus += 1
    max_listings = business_count + trade_attache_bonus
    # v2.3: guarantee at least 1 listing slot even for no-business sellers
    # (so T3 traders and trash-pile drop sellers can list a lot).
    if max_listings < 1:
        max_listings = 1
    existing_listings = await db.market_listings.count_documents({"seller_id": user_id, "status": "active"})
    if not instant and existing_listings >= max_listings:
        raise HTTPException(
            status_code=400,
            detail=f"Лимит: {max_listings} активных листингов на продажу ресурсов. "
                   "Снимите текущий листинг перед созданием нового."
        )

    # Check user's global resources (tutorial-reward slot `<res>_tutorial`
    # lives under a separate key and is intentionally NOT counted here).
    user_resources = user.get("resources", {})
    total_available = int(user_resources.get(data.resource_type, 0))
    
    if total_available < amount:
        # Translate resource name for error message
        res_name = data.resource_type
        for biz_key, biz_val in BUSINESSES.items():
            if biz_val.get("produces") == data.resource_type:
                name_obj = biz_val.get("name", {})
                if isinstance(name_obj, dict):
                    res_name = name_obj.get("ru", data.resource_type)
                break
        raise HTTPException(status_code=400, detail=f"Недостаточно ресурсов. Доступно: {total_available}")

    # Attribute the listing to one of seller's businesses that produces this resource
    # (run BEFORE deducting resources so we never deduct on a failed flow).
    # Priority: business with an active tax_haven contract (so the patron levy is
    # actually applied on sale and matches UI). Falls back to any matching business.
    attributed_biz_id = None
    try:
        matching_bizs = await db.businesses.find(
            _list_create_query,
            {"_id": 0, "id": 1, "business_type": 1, "contract_id": 1}
        ).to_list(100)
        candidates = []
        for biz in matching_bizs:
            bt_cfg = resolve_business_config(biz.get("business_type", "")) or {}
            if bt_cfg.get("produces") == data.resource_type:
                candidates.append(biz)
        for biz in candidates:
            if biz.get("contract_id"):
                c = await db.contracts.find_one(
                    {"id": biz["contract_id"], "status": "active", "type": "tax_haven"},
                    {"_id": 0, "id": 1},
                )
                if c:
                    attributed_biz_id = biz["id"]
                    break
        if not attributed_biz_id and candidates:
            attributed_biz_id = candidates[0]["id"]
    except Exception as e:
        logger.warning(f"list-resource attribution failed: {e}")
        attributed_biz_id = None

    await market_commit.validate_price(db, data.resource_type, price)

    # Create listing
    listing = {
        "id": str(uuid.uuid4()),
        "seller_id": user_id,
        "seller_email": user.get("email"),
        "seller_username": user.get("username") or current_user.display_name,
        "business_id": attributed_biz_id,
        "resource_type": data.resource_type,
        "amount": amount,
        "initial_amount": amount,                 # the order book shows how much of the order is filled
        "price_per_unit": price,
        "total_price": round(amount * price, 9),
        "status": "matching" if instant else "active",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await market_commit.list_stock(db, listing, None if instant else max_listings)

    logger.info(f"Resource listing created: {amount} {data.resource_type} @ {price} GRAM by {user.get('username')}")
    # Daily activity: listing resources for sale counts as the seller's sell action.
    await bump_daily_trade(user, sold=amount)

    # Estimate how much of this potential sale would be withheld for credit
    # repayment, so the frontend can warn the seller.
    credit_estimate = await estimate_credit_deduction(
        db,
        user_id,
        listing["total_price"],
        seller_wallet=user.get("wallet_address"),
    )

    quest_engine.fire(user_id, "market_list", 1, unique=f"lot:{listing.get('id')}")
    return {"status": "listed", "listing": listing, "credit_estimate": credit_estimate}


@api_router.post("/market/cancel/{listing_id}")
async def cancel_listing(listing_id: str, current_user: User = Depends(get_current_user)):
    db = _trade_db()
    from core.lot_returns import cancel
    receipt, _ = await cancel(db, listing_id, current_user.id)
    return {"status": "cancelled", "listing_id": listing_id, "returned": receipt["amount"]}


class ListingEditRequest(BaseModel):
    amount: int
    price_per_unit: Optional[float] = None   # TON per 1 unit, like /market/list-resource; None = keep the price


async def _lot_text(key: str, user: Optional[dict], **kw) -> str:
    import market_lot_text as _mlt
    from core.notif_i18n import user_lang
    return _mlt.text(key, user_lang(user), **kw)


@api_router.post("/market/listing/{listing_id}/edit")
async def edit_listing(listing_id: str, data: ListingEditRequest, current_user: User = Depends(get_current_user)):
    """Change a lot's amount (and price) — as if it was taken off and listed again: what is left in the lot goes
    back to the warehouse, the new amount is taken from it, a NEW lot is created (new time: the City Market's wait
    starts again). Atomic: a purchase in the same second is counted, never lost or doubled."""
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    lot = await db.market_listings.find_one({"id": listing_id}, {"_id": 0})
    if not lot or lot.get("status") != "active":
        raise HTTPException(status_code=409, detail=await _lot_text("gone", user))
    uid = user.get("id")
    if lot.get("seller_id") != uid and not (user.get("email") and lot.get("seller_email") == user.get("email")):
        raise HTTPException(status_code=403, detail="Not your listing")
    if lot.get("tutorial") or lot.get("is_bot"):
        raise HTTPException(status_code=400, detail=await _lot_text("not_editable", user))
    res = lot.get("resource_type") or ""
    amount = int(data.amount)
    if amount <= 0:
        raise HTTPException(status_code=400, detail=await _lot_text("amount_positive", user))
    if market_maker.is_tier1(res) and amount < market_maker.TIER1_MIN_LOT:
        raise HTTPException(status_code=400, detail=await _lot_text("tens", user, n=market_maker.TIER1_MIN_LOT))

    # price: anyone may change it (level-0 sellers too, since 15 Nov 2026)
    if data.price_per_unit is not None:
        price = round(float(data.price_per_unit), 9)
        if price < 0.0001:
            raise HTTPException(status_code=400, detail="Слишком низкая цена")
    else:
        price = float(lot.get("price_per_unit") or 0)
    await market_commit.validate_price(db, res, price)

    if amount > NO_BUSINESS_LOT_CAP:
        _eb = await db.businesses.count_documents({**owner_businesses_query(await resolve_owner_keys(db, uid)),
                                                   "tutorial": {"$ne": True}})
        if not _eb:
            raise HTTPException(status_code=400, detail=await _lot_text("no_business_cap", user, n=NO_BUSINESS_LOT_CAP))

    have = int((user.get("resources") or {}).get(res, 0) or 0)
    if amount > have + int(lot.get("amount") or 0):
        raise HTTPException(status_code=400, detail=await _lot_text("not_enough", user, n=have + int(lot.get("amount") or 0)))

    from pymongo import ReturnDocument as _RD
    now_iso = datetime.now(timezone.utc).isoformat()
    before = await db.market_listings.find_one_and_update(
        {"id": listing_id, "status": "active"},
        {"$set": {"status": "replaced", "replaced_at": now_iso}},
        return_document=_RD.BEFORE,
    )
    if not before:
        raise HTTPException(status_code=409, detail=await _lot_text("gone", user))
    left = int(before.get("amount") or 0)            # what was REALLY left (a purchase may have just happened)
    need = amount - left                              # > 0: from the warehouse · < 0: back to the warehouse
    if need > 0:
        took = await db.users.update_one({"id": uid, f"resources.{res}": {"$gte": need}},
                                         {"$inc": {f"resources.{res}": -need}})
        if not getattr(took, "modified_count", 0):
            await db.market_listings.update_one({"id": listing_id, "status": "replaced"},
                                                {"$set": {"status": "active"}, "$unset": {"replaced_at": ""}})
            fresh = await db.users.find_one({"id": uid}, {"_id": 0, "resources": 1}) or {}
            raise HTTPException(status_code=400, detail=await _lot_text(
                "not_enough", user, n=int((fresh.get("resources") or {}).get(res, 0) or 0) + left))
    elif need < 0:
        await db.users.update_one({"id": uid}, {"$inc": {f"resources.{res}": -need}})

    new_lot = {k: v for k, v in before.items() if k not in ("_id", "status", "replaced_at", "sold_at", "sold_via")}
    new_lot.update({
        "id": str(uuid.uuid4()),
        "amount": amount,
        "price_per_unit": price,
        "total_price": round(amount * price, 6),
        "status": "active",
        "created_at": now_iso,                     # listed anew: the City Market's wait starts again
        "edited_from": listing_id,
    })
    await db.market_listings.insert_one(dict(new_lot))
    await db.market_listings.update_one({"id": listing_id}, {"$set": {"replaced_by": new_lot["id"]}})
    try:
        await db.transactions.insert_one({
            "id": str(uuid.uuid4()), "tx_type": "lot_edit", "user_id": uid, "status": "completed",
            "amount_ton": 0.0, "resource_type": res, "old_amount": left, "new_amount": amount,
            "old_price_per_unit": float(before.get("price_per_unit") or 0), "new_price_per_unit": price,
            "listing_id": new_lot["id"], "created_at": now_iso,
        })
    except Exception as _te:
        logger.debug(f"lot_edit history skipped: {_te}")
    logger.info(f"lot edited {listing_id} → {new_lot['id']}: {left} → {amount} {res} @ {price} GRAM by {user.get('username')}")
    return {"status": "edited", "listing": new_lot, "old_amount": left,
            "taken_from_warehouse": max(0, need), "returned_to_warehouse": max(0, -need)}
