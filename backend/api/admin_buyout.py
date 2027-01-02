"""Admin: buying resources from the market."""
import uuid
from typing import Optional, Dict, List
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

import quests as quest_engine
import market_maker
from core import market_commit, warehouse as warehouse_rules, atomic, treasury
from core.settlement import settle, credit_proceeds
from business_config import RESOURCE_TYPES, get_warehouse_weight
from core.helpers import OWNER_FIELDS
from api.access import get_admin_user
from api.base import _trade_db, db, logger
from api.business_sales import get_business_sale_tax_rate
from api.marketplace import _notify_after_commit, market_analytics_city_id
from api.models import User
from api.my_businesses import _buff_value_for, get_user_active_buffs_all

admin_router = APIRouter(prefix="/api/admin")


# ==================== ADMIN BUYOUT (Выкук ресурсов «под левым именем») ====================

async def _admin_buyout_apply_sale(listing: dict, amount: int, buyer_nick: str, admin_name: str,
                                   *, payout: str = None, skip_listing_update: bool = False,
                                   city_market: bool = False, buyer_label: Optional[Dict[str, str]] = None):
    """Execute the seller-side of a P2P sale for an admin buyout.
    buyer_label {lang: name}: a named buyer (an oligarch) — the seller is told «<name> bought …», not «the City».

    Replicates /market/buy seller economics (tier tax + seller buffs + treasury tax, no referral split); the
    seller is paid bonus, so no credit deduction or tax-haven levy applies. There is NO buyer
    balance (the buyer is a masked bot; no treasury balance is tracked)."""
    db = _trade_db()
    resource_type = listing["resource_type"]
    price_per_unit = float(listing["price_per_unit"])
    total_cost = round(amount * price_per_unit, 6)

    tax_settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    resource_info = RESOURCE_TYPES.get(resource_type, {})
    resource_tier = resource_info.get("tier", 1)
    tax_rate = await get_business_sale_tax_rate(tax_settings, resource_tier)
    seller_buffs_all = await get_user_active_buffs_all(listing["seller_id"])
    tax_reduction = _buff_value_for(seller_buffs_all, "trade_tax_reduction", 0.0)
    license_mult = _buff_value_for(seller_buffs_all, "trade_fee_multiplier", 1.0)
    effective_tax_rate = max(0.0, tax_rate - tax_reduction)
    seller_tax = round(total_cost * effective_tax_rate * license_mult, 6)
    seller_receives = round(total_cost - seller_tax, 6)

    seller_filter = {"id": listing["seller_id"]}
    if listing.get("seller_email"):
        seller_filter = {"email": listing["seller_email"]}

    # Credit the seller (post-tax proceeds). Owner's rule (20 Dec 2026): everything the City (the City Market or
    # the administration's buyout) buys from players is paid on the bonus balance.
    if payout not in (None, "bonus"):
        raise HTTPException(422, "invalid_buyout_funding")
    allocation = settle({"from_real": 0, "from_bonus": total_cost}, max(0, seller_receives))
    seller_receives, seller_tax = allocation.proceeds, allocation.fee
    if seller_receives and not await credit_proceeds(db, seller_filter, allocation):
        raise HTTPException(409, "seller_missing")
    # The City never pays real money for goods. Credit repayment and the tax-haven levy take only real income, so a
    # sale to the City repays nothing and pays no levy: bonus must never turn into real money (owner's rule; wiki
    # «credit»).
    credit_total_deducted = 0.0

    # Update the listing (partial or fully sold). Skipped when the caller
    # (City Market) already reserved the units atomically.
    if not skip_listing_update:
        new_amount = listing["amount"] - amount
        if new_amount <= 0:
            await db.market_listings.update_one(
                {"id": listing["id"]},
                {"$set": {"status": "sold", "sold_at": datetime.now(timezone.utc).isoformat(),
                          "amount": 0, "total_price": 0, "sold_via": "city_market" if city_market else "admin_buyout"}},
            )
        else:
            await db.market_listings.update_one(
                {"id": listing["id"]},
                {"$set": {"amount": new_amount, "total_price": round(new_amount * price_per_unit, 6)}},
            )

    # City/admin buyouts have no independent referral base.
    admin_tax = seller_tax

    await treasury.add(db, {
        "market_tax": admin_tax,
        "resource_sales_tax": admin_tax,
        "resource_sales_count": 1,
        "total_tax": admin_tax,
    })

    # Transaction record — recorded as a normal market sale (`market_purchase`)
    # so the seller sees it in history as "Продажа ресурсов" with the NET amount
    # (post-tax). The buyer is a masked bot nick (not a real user account).
    seller_net_after_credit = round(seller_receives - credit_total_deducted, 6)
    tx = {
        "id": str(uuid.uuid4()),
        "tx_type": "market_purchase",
        "type": "market_purchase",
        "from_address": buyer_nick,
        "to_address": listing["seller_id"],
        "buyer_id": buyer_nick,
        "buyer_username": buyer_nick,
        "seller_id": listing["seller_id"],
        "amount_ton": total_cost,
        "amount": total_cost,
        "tax": seller_tax,
        "credit_deducted": credit_total_deducted,
        "seller_net_after_credit": seller_net_after_credit,
        "resource_type": resource_type,
        "resource_amount": amount,
        "listing_id": listing.get("id"),
        # Internal flags (not shown to players) — used by the admin buyout logs.
        "paid_real": 0.0, "paid_bonus": total_cost,
        "seller_real": allocation.real, "seller_bonus": allocation.bonus,
        "tax_real": allocation.real_fee, "tax_bonus": allocation.bonus_fee,
        "is_admin_buyout": not city_market,
        "is_city_market": city_market,
        "to_balance": "bonus",
        "seller_paid_to": allocation.paid_to,
        "admin_nick": buyer_nick,
        "admin_executor": admin_name,
        "status": "completed",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.transactions.insert_one(tx)
    # the seller's «Продать» quests and the league (units, GRAM after the tax, points): a purchase by the City counts
    # like a sale to a player (owner, 5 Dec 2026); once per transaction
    atomic.later(quest_engine.fire_sale, listing.get("seller_id"), None, amount, unique=f"sale:{tx['id']}",
                           ton=total_cost, earned=seller_receives, city=True)
    try:                                          # the order book's tape: the City's purchase is a trade too
        import spot_market as _spot
        await _spot.record_trade(db, listing, market_analytics_city_id() if city_market else buyer_nick, amount, total_cost)
    except Exception as _tt_e:
        logger.debug(f"trade tape (buyout): {_tt_e}")
    try:
        import market_analytics as _mka
        await _mka.record_trade(
            db, resource=resource_type, units=amount, total_ton=total_cost,
            source="city_buy" if city_market else "p2p",
            buyer_id=market_analytics_city_id() if city_market else None,
            buyer_name="" if city_market else buyer_nick,
            seller_id=listing.get("seller_id"), seller_name=listing.get("seller_username") or "", ref=listing.get("id"))
    except Exception as _mka_e:
        logger.debug(f"market_trades buyout: {_mka_e}")

    # Notify the seller (same UX as a normal market sale): «Город купил …» / «@name купил …», in their language.
    # background: a buyout of N lots must not wait N Telegram round-trips
    try:
        from core.sale_notify import notify_sale
        seller_doc = await db.users.find_one(seller_filter, {"_id": 0})
        if seller_doc:
            from core.notif_i18n import user_lang as _sl
            _named = (buyer_label or {}).get(_sl(seller_doc)) or (buyer_label or {}).get("en")
            await _notify_after_commit(notify_sale,
                db, seller_doc, city=bool(city_market) and not _named, buyer_name=_named or (None if city_market else buyer_nick),
                amount=amount, resource=resource_type, gross_ton=total_cost, net_ton=seller_net_after_credit,
                to_bonus=True, background=True,
            )
    except Exception as _e:
        logger.warning(f"admin buyout seller-notify failed: {_e}")

    return {
        "listing_id": listing.get("id"),
        "seller_id": listing["seller_id"],
        "seller_username": listing.get("seller_username"),
        "resource_type": resource_type,
        "amount": amount,
        "total_cost_ton": total_cost,
        "tax_ton": seller_tax,
        "seller_received_ton": seller_receives,
        "buyer_nick": buyer_nick,
        "to_balance": "bonus",
    }


@admin_router.get("/buyout/nicks")
async def admin_buyout_nicks(admin: User = Depends(get_admin_user)):
    """Return the pool of 50 masked buyer nicknames for the buyout UI."""
    from core.admin_buyout_names import ADMIN_BUYOUT_NICKS
    return {"nicks": ADMIN_BUYOUT_NICKS}


@admin_router.get("/buyout/overview")
async def admin_buyout_overview(
    admin: User = Depends(get_admin_user),
    search: str = "",
    resource: str = "all",
    status: str = "all",   # all | with_lots
    sort: str = "units_desc",
):
    """Business owners overview for the buyout panel.

    Returns per-player rows (buildings, warehouse fill, active P2P lots, units
    available to buy) plus top-line statistics. Only resources actively listed
    on the P2P market are buyable (owners without lots show 0)."""
    # Active, non-bot player listings
    listing_query = {"status": "active", "is_bot": {"$ne": True}, "seller_id": {"$ne": "BOT_ADMIN"}}
    all_listings = await db.market_listings.find(listing_query, {"_id": 0}).to_list(100000)

    # Group listings by seller_id
    listings_by_seller = {}
    for lst in all_listings:
        sid = lst.get("seller_id")
        if not sid:
            continue
        listings_by_seller.setdefault(sid, []).append(lst)

    # All users owning at least one business
    owner_ids = await db.businesses.distinct("owner")
    owner_wallets = await db.businesses.distinct("owner_wallet")
    id_pool = list({*[o for o in owner_ids if o], *[w for w in owner_wallets if w]})
    users = await db.users.find(
        {"$or": [{"id": {"$in": id_pool}}, {"wallet_address": {"$in": id_pool}}]},
        {"_id": 0, "id": 1, "username": 1, "display_name": 1, "email": 1,
         "wallet_address": 1, "resources": 1, "balance_ton": 1},
    ).to_list(100000)

    total_businesses = await db.businesses.count_documents({})

    # everything the rows need, read at once: who owns which business (by any of the player's identifiers), its buffs
    businesses = await db.businesses.find({}, {"_id": 0}).to_list(None)
    buffs = await warehouse_rules.buff_map_for(db, businesses)
    owned = {}
    for b in businesses:
        for key in {b.get("owner"), b.get("owner_wallet")} - {None, ""}:
            owned.setdefault(key, []).append(b)
    lots_by_email = {}
    for lst in all_listings:
        if lst.get("seller_email"):
            lots_by_email.setdefault(lst["seller_email"], []).append(lst)

    rows = []
    total_units_on_market = 0
    for user in users:
        uid = user.get("id")
        seller_lots = listings_by_seller.get(uid, [])
        # match by email too (some listings are email-keyed)
        if user.get("email"):
            seller_lots = seller_lots + [lst for lst in lots_by_email.get(user["email"], ()) if lst.get("seller_id") != uid]

        # Resource filter for lots
        if resource and resource != "all":
            filtered_lots = [l for l in seller_lots if l.get("resource_type") == resource]
        else:
            filtered_lots = seller_lots

        lots = []
        weighted_listed = 0
        units_available = 0
        for lst in seller_lots:
            weighted_listed += int(lst.get("amount") or 0) * get_warehouse_weight(lst.get("resource_type"))
        for lst in filtered_lots:
            rt = lst.get("resource_type")
            meta = RESOURCE_TYPES.get(rt, {})
            amt = int(lst.get("amount") or 0)
            ppu = float(lst.get("price_per_unit") or 0)
            units_available += amt
            lots.append({
                "listing_id": lst.get("id"),
                "resource_type": rt,
                "resource_name": meta.get("name_ru", rt),
                "icon": meta.get("icon", "📦"),
                "tier": meta.get("tier", 1),
                "amount": amt,
                "price_per_unit_ton": ppu,
                "price_per_unit_city": round(ppu * 1000, 2),
                "total_city": round(amt * ppu * 1000, 2),
            })

        # Building count
        keys = {user.get(k) for k in OWNER_FIELDS} - {None, ""}
        mine = list({id(b): b for k in keys for b in owned.get(k, ())}.values())
        buildings = len(mine)
        used = int(warehouse_rules.used_by_resources(user.get("resources")) + weighted_listed)
        capacity = int(warehouse_rules.total_capacity(mine, buffs, user))
        fill_pct = int(round(used / capacity * 100)) if capacity > 0 else 0

        row = {
            "player_id": uid,
            "username": user.get("username") or user.get("display_name") or "Anonymous",
            "display_name": user.get("display_name") or user.get("username") or "",
            "email": user.get("email"),
            "balance_ton": round(float(user.get("balance_ton") or 0), 4),
            "buildings": buildings,
            "warehouse_used": used,
            "warehouse_capacity": capacity,
            "warehouse_pct": fill_pct,
            "lots": lots,
            "lots_count": len(lots),
            "units_available": units_available,
            "has_lots": len(lots) > 0,
        }
        total_units_on_market += units_available
        rows.append(row)

    # Status filter
    if status == "with_lots":
        rows = [r for r in rows if r["has_lots"]]

    # Search filter
    if search:
        q = search.strip().lower()
        rows = [r for r in rows if q in (r["username"] or "").lower()
                or q in (r["display_name"] or "").lower()
                or q in (r["email"] or "").lower()
                or q in (r["player_id"] or "").lower()]

    # Sort
    if sort == "units_desc":
        rows.sort(key=lambda r: r["units_available"], reverse=True)
    elif sort == "warehouse_desc":
        rows.sort(key=lambda r: r["warehouse_pct"], reverse=True)
    elif sort == "buildings_desc":
        rows.sort(key=lambda r: r["buildings"], reverse=True)
    elif sort == "username_asc":
        rows.sort(key=lambda r: (r["username"] or "").lower())

    return {
        "stats": {
            "total_businesses": total_businesses,
            "total_owners": len(rows) if status != "with_lots" else len([r for r in rows]),
            "total_units_on_market": total_units_on_market,
            "resource_filter": resource,
        },
        "rows": rows,
    }


class AdminBuyoutItem(BaseModel):
    listing_id: str
    amount: int


class AdminBuyoutExecute(BaseModel):
    request_id: str
    items: List[AdminBuyoutItem]
    mask_mode: str = "auto"          # auto | specific
    bot_username: Optional[str] = None


@admin_router.post("/buyout/execute")
async def admin_buyout_execute(data: AdminBuyoutExecute, admin: User = Depends(get_admin_user)):
    return await atomic.once(db, "admin_buyout", admin.id, data.request_id, data.model_dump(),
                             lambda store, op: _buyout_batch(store, data, admin, op))


async def _buyout_batch(db, data, admin, op):
    if len({item.listing_id for item in data.items}) != len(data.items) or len(data.items) > 100:
        raise HTTPException(422, "invalid_batch")
    from core.admin_buyout_names import pick_buyout_nick, ADMIN_BUYOUT_NICKS

    if not data.items:
        raise HTTPException(status_code=400, detail="Не выбрано ни одного лота")

    if data.mask_mode == "specific":
        if not data.bot_username or data.bot_username not in ADMIN_BUYOUT_NICKS:
            raise HTTPException(status_code=400, detail="Выберите корректного бота из пула")

    import time as _time
    _t0 = _time.monotonic()
    admin_name = admin.username or admin.email or "admin"
    cap_city = (await market_maker.get_config(db))["bonus_daily_cap_city"]      # the City's daily bonus budget
    results = []
    total_units = 0
    total_cost_ton = 0.0
    total_tax_ton = 0.0
    per_resource = {}

    for item in data.items:
        if item.amount <= 0:
            continue
        listing = await db.market_listings.find_one(
            {"id": item.listing_id, "status": "active", "is_bot": {"$ne": True}},
            {"_id": 0},
        )
        if not listing:
            continue
        amount = min(int(item.amount), int(listing.get("amount") or 0))
        if amount <= 0:
            continue
        buyer_nick = data.bot_username if data.mask_mode == "specific" else pick_buyout_nick()
        await market_commit.validate_price(db, listing["resource_type"], listing["price_per_unit"])
        await market_maker.reserve_bonus_budget(db, round(amount * float(listing["price_per_unit"]), 6),
                                                cap_city=cap_city)
        res = await _admin_buyout_apply_sale(listing, amount, buyer_nick, admin_name)
        results.append(res)
        total_units += res["amount"]
        total_cost_ton += res["total_cost_ton"]
        total_tax_ton += res["tax_ton"]
        rt = res["resource_type"]
        meta = RESOURCE_TYPES.get(rt, {})
        if rt not in per_resource:
            per_resource[rt] = {"resource_name": meta.get("name_ru", rt), "icon": meta.get("icon", "📦"), "units": 0, "cost_city": 0.0}
        per_resource[rt]["units"] += res["amount"]
        per_resource[rt]["cost_city"] += round(res["total_cost_ton"] * 1000, 2)

    if not results:
        raise HTTPException(status_code=400, detail="Нет активных лотов для выкупа (возможно, уже проданы)")

    await db.admin_logs.insert_one({
        "action": "admin_buyout", "operation_id": op,
        "admin": admin_name,
        "mask_mode": data.mask_mode,
        "bot_username": data.bot_username if data.mask_mode == "specific" else "auto",
        "purchased_count": len(results),
        "total_units": total_units,
        "total_cost_ton": round(total_cost_ton, 6),
        "total_tax_ton": round(total_tax_ton, 6),
        "details": results,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    logger.info(f"⏱ admin buyout: {len(results)} lots in {(_time.monotonic() - _t0):.2f}s")

    return {
        "status": "completed",
        "purchased_count": len(results),
        "total_units": total_units,
        "total_cost_ton": round(total_cost_ton, 6),
        "total_cost_city": round(total_cost_ton * 1000, 2),
        "total_tax_ton": round(total_tax_ton, 6),
        "total_tax_city": round(total_tax_ton * 1000, 2),
        "per_resource": per_resource,
        "details": results,
    }


@admin_router.get("/buyout/logs/{player_id}")
async def admin_buyout_logs(player_id: str, admin: User = Depends(get_admin_user)):
    """Recent sale / buyout transactions for a player (Логи button in the table)."""
    txs = await db.transactions.find(
        {"$or": [{"seller_id": player_id}, {"user_id": player_id}],
         "tx_type": {"$in": ["admin_buyout", "market_purchase", "resource_sale"]}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(50)
    for tx in txs:
        # Display net (post-tax) amount for sales, like the history page does.
        if tx.get("seller_net_after_credit") is not None:
            tx["display_amount_ton"] = tx["seller_net_after_credit"]
        else:
            tx["display_amount_ton"] = round(float(tx.get("amount_ton", 0) or 0) - float(tx.get("tax", 0) or 0), 6)
    return {"player_id": player_id, "logs": txs}


@admin_router.get("/market/all-listings")
async def admin_all_market_listings(
    resource: str = "all", search: str = "", admin: User = Depends(get_admin_user)
):
    """Торги: все активные объявления на продажу ресурсов (для админ-модерации)."""
    query = {"status": "active", "is_bot": {"$ne": True}, "tutorial": {"$ne": True}}
    if resource and resource != "all":
        query["resource_type"] = resource
    listings = await db.market_listings.find(query, {"_id": 0}).sort("created_at", -1).to_list(1000)
    s = (search or "").strip().lower()
    rows = []
    for l in listings:
        seller_name = l.get("seller_username") or ""
        seller_id = l.get("seller_id") or ""
        if s and s not in seller_name.lower() and s not in str(seller_id).lower():
            continue
        rt = l.get("resource_type")
        meta = RESOURCE_TYPES.get(rt, {})
        ppu_ton = float(l.get("price_per_unit", 0) or 0)
        rows.append({
            "listing_id": l.get("id"),
            "seller_id": seller_id,
            "seller_username": seller_name,
            "resource_type": rt,
            "resource_name": meta.get("name_ru", rt),
            "icon": meta.get("icon", "📦"),
            "tier": meta.get("tier", 1),
            "amount": int(l.get("amount", 0) or 0),
            "price_per_unit_city": round(ppu_ton * 1000, 2),
            "total_city": round(float(l.get("total_price", 0) or 0) * 1000, 2),
            "created_at": l.get("created_at"),
        })
    return {"listings": rows, "total": len(rows)}


@admin_router.delete("/market/listing/{listing_id}")
async def admin_delete_market_listing(listing_id: str, admin: User = Depends(get_admin_user),
                                      reason: str = "admin_removed", expected_amount: Optional[int] = None):
    from core.lot_returns import cancel
    if not reason.strip() or len(reason) > 160:
        raise HTTPException(422, "invalid_return_reason")
    receipt, fresh = await cancel(db, listing_id, admin.id, reason=reason.strip(), expected=expected_amount)
    rtype, amount = receipt["resource"], receipt["amount"]
    seller_filter = {"id": receipt["seller_id"]}
    if not fresh:
        return {"status": "removed", "listing_id": listing_id, "returned": {"resource": rtype, "amount": amount}}
    # Notify the seller (localized) that admin removed the lot and returned goods.
    try:
        from core.notify import notify_user, notify_user_background
        from core.notif_i18n import user_lang
        seller_doc = await db.users.find_one(seller_filter, {"_id": 0})
        if seller_doc and rtype and amount > 0:
            lang = user_lang(seller_doc)
            from core.notif_i18n import resource_label
            res_name = resource_label(rtype, lang, icon=False)   # in-game name in all 9 languages
            notify_user_background(
                db, seller_doc, title=None, message=None,
                type_key="market_lot_returned", priority="info",
                i18n_key="market_lot_returned",
                i18n_vars={"res": res_name, "amount": amount},
            )
    except Exception as _e:
        logger.warning(f"admin_delete_market_listing notify failed: {_e}")
    return {"status": "removed", "listing_id": listing_id, "returned": {"resource": rtype, "amount": amount}}
