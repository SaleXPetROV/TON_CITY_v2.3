"""Forced-seizure engine (GRAM CITY repossession).

A business is repossessed and force-listed on the marketplace when either:
  • its durability sat at 0 for >= 7 days (reason='durability_zero'), or
  • a collateral credit defaulted past its grace period (reason='credit_default').

The former owner CANNOT delist a seized business (support only). On purchase the
business durability is fully restored and the seizure flags cleared. Proceeds go
to the former owner's REAL balance minus tax; for credit defaults the outstanding
debt is repaid first and only the remainder reaches the owner.

Pricing is FROZEN at seizure time so later price-balance changes never move it:
    price(TON) = max(map price of the cell, base_cost_ton)      # value of level 1
               + Σ(upgrade.city / 1000)                      # $CITY → TON
               + Σ(upgrade.resource_qty × resource_price_ton)  # current market price of the resource
for every upgrade from level 2 up to the current level (seizure_price_breakdown).
"""
import uuid
import logging
from datetime import datetime, timezone, timedelta

from business_config import (
    BUSINESSES,
    UPGRADE_COSTS_TABLE,
    RESOURCE_TYPES,
    BUSINESS_KEY_MAP,
)

logger = logging.getLogger(__name__)

SEIZURE_SYSTEM_SELLER = "GRAM CITY"
ZERO_DURABILITY_SEIZE_DAYS = 7
CREDIT_DEFAULT_GRACE_DAYS = 7  # a credit overdue this long with NO payment at all → the collateral is seized


def credit_in_default(credit: dict, now=None) -> bool:
    """The ONE rule for seizing a collateral (used by the daily credit job and the seizure sweep).

    A credit is in default when it has been «overdue» (no payment for `overdue_penalty_days`, see
    background_tasks.process_credits) for CREDIT_DEFAULT_GRACE_DAYS more days and NOTHING was paid
    since it became overdue. Any payment, however small, clears «overdue» (credit_payment_clears_overdue),
    so a borrower who keeps repaying never loses the business. Only level 1+ businesses can be collateral
    (a credit is 30 % of the business value at most — server.apply_for_credit)."""
    if credit.get("status") != "overdue" or float(credit.get("remaining", 0) or 0) <= 0:
        return False
    since = _parse_iso(credit.get("overdue_since"))
    if not since:
        return False
    now = now or datetime.now(timezone.utc)
    if since > now - timedelta(days=CREDIT_DEFAULT_GRACE_DAYS):
        return False
    if credit.get("contract_version") == 2:
        return True  # Full cure changes the status inside the payment transaction.
    last = _parse_iso(credit.get("last_payment"))
    return not (last and last > since)


def credit_payment_clears_overdue(credit: dict, new_remaining: float) -> dict:
    """$set fields after a payment: any payment while «overdue» brings the credit back to «active»."""
    if new_remaining > 0 and credit.get("status") == "overdue":
        return {"status": "active", "overdue_since": None, "is_doubled_rate": False}
    return {}


async def seize_credit_collateral(db, credit: dict) -> dict:
    """Seize the collateral of a defaulted credit: GRAM CITY lists it (seize_business), the credit becomes
    «defaulted» and keeps its debt — the sale repays it first, the rest goes to the former owner."""
    from core import atomic
    return await atomic.run(db, lambda store: _seize_overdue(store, credit["id"]))


async def _seize_overdue(db, credit_id):
    credit = await db.credits.find_one({"id":credit_id})
    if not credit or not credit_in_default(credit):
        return None
    biz = await db.businesses.find_one(
        {"id": credit.get("collateral_business_id"), "is_seized": {"$ne": True}}, {"_id": 0})
    if not biz:
        return None
    if biz.get("owner") not in {credit.get("borrower_id"),credit.get("borrower_wallet")} or not biz.get("owner"):
        return None
    listing = await seize_business(db, biz, "credit_default")
    if listing:
        debt = default_debt(credit)
        await db.land_listings.update_one(
            {"id": listing["id"]},
            {"$set": {"credit_id": credit.get("id"),
                      "credit_remaining_at_seizure": debt["remaining"]}})
        await db.credits.update_one({"id": credit.get("id")},
                                    {"$set": {"status": "defaulted",
                                              "collateral_seized": True,
                                              "seized_listing_id": listing["id"],
                                              "seized_at": _now_iso(),
                                              # the sale of the business repays this: principal + DOUBLE interest
                                              "remaining": debt["remaining"],
                                              "default_total_debt": debt["total"],
                                              "default_penalty": debt["penalty"]}})
    return listing


def default_debt(credit: dict) -> dict:
    """What the project takes from the sale of a seized collateral: the borrowed amount plus DOUBLE the
    interest, minus everything already paid. Rate 15 %, borrowed 10 → 10 × (1 + 2 × 0.15) = 13 minus payments
    (instead of the normal 11.5). Never less than the debt that is still open."""
    principal = float(credit.get("amount", 0) or 0)
    rate = float(credit.get("interest_rate", 0) or 0)
    remaining = float(credit.get("remaining", 0) or 0)
    total_debt = float(credit.get("total_debt", principal * (1 + rate)) or 0)
    paid = max(0.0, float(credit.get("paid", total_debt - remaining) or 0))
    total = round(principal * (1 + 2 * rate), 6)
    new_remaining = round(max(remaining, total - paid), 6)
    return {"total": total, "remaining": new_remaining, "penalty": round(new_remaining - remaining, 6)}


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(v):
    if not v:
        return None
    try:
        s = str(v).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


async def _resource_price_ton(db, resource_type: str) -> float:
    """Current market price of one unit (TON). Prices in RESOURCE_TYPES.base_price and in market_prices "current"
    (the price table the market uses, admin edits included) are in $CITY (1 TON = 1000 $CITY)."""
    meta = RESOURCE_TYPES.get(resource_type, {}) or {}
    base_city = float(meta.get("base_price", 0.01) or 0.01)
    doc = await db.market_prices.find_one({"type": "current"}, {"_id": 0, "prices": 1})
    if not doc:
        doc = await db.admin_settings.find_one({"type": "market_prices"}, {"_id": 0, "prices": 1})
    stored = (doc or {}).get("prices", {}) if doc else {}
    try:
        price_city = float(stored.get(resource_type, base_city) or base_city)
    except (TypeError, ValueError):
        price_city = base_city
    return price_city / 1000.0


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _cfg(business_type):
    mapped = BUSINESS_KEY_MAP.get(business_type, business_type)
    return (BUSINESSES.get(mapped) or BUSINESSES.get(business_type) or {}), mapped


async def cell_price_ton(db, business: dict, plot: dict = None) -> float:
    """Current map price (TON) of the island cell under the business — what a level-1 business there costs."""
    b, p = business or {}, plot or {}
    x = next((v for v in (b.get("x"), b.get("plot_x"), p.get("x")) if v is not None), None)
    y = next((v for v in (b.get("y"), b.get("plot_y"), p.get("y")) if v is not None), None)
    if x is None or y is None:
        return 0.0
    island_id = b.get("island_id") or b.get("city_id") or p.get("island_id") or p.get("city_id") or "ton_island"
    isl = await db.islands.find_one({"id": island_id}, {"_id": 0, "cells": 1})
    if not isl and island_id != "ton_island":
        isl = await db.islands.find_one({"id": "ton_island"}, {"_id": 0, "cells": 1})
    for c in (isl or {}).get("cells") or []:
        try:
            cx, cy = int(c.get("x")), int(c.get("y"))
            w, h = int(c.get("w") or 1), int(c.get("h") or 1)
            if cx <= int(x) < cx + w and cy <= int(y) < cy + h:
                return _num(c.get("price_ton", c.get("price")))
        except (TypeError, ValueError):
            continue
    return 0.0


async def seizure_price_breakdown(db, business: dict, level: int = None) -> dict:
    """Fair price (TON) of a seized business, by its level:
         level-1 value = map price of its cell (plot price if the cell is unknown), never below the base build cost
       + every upgrade from level 2 up to the level: $CITY part / 1000 + resource qty × current resource price.
    Upgrade costs come from UPGRADE_COSTS_TABLE — the same table (admin overrides included) the upgrade charges."""
    business = business or {}
    cfg, mapped = _cfg(business.get("business_type"))
    base_cost = _num(cfg.get("base_cost_ton")) or 5.0
    plot = None
    if business.get("plot_id"):
        plot = await db.plots.find_one({"id": business["plot_id"]}, {"_id": 0})
    cell = await cell_price_ton(db, business, plot)
    if cell <= 0 and plot:
        cell = _num(plot.get("price_ton")) or _num(plot.get("price"))
    if cell <= 0:
        cell = _num(business.get("zero_map_price"))
    level1 = max(cell, base_cost)

    if level is None:
        try:
            level = int(business.get("level", 1) or 1)
        except (TypeError, ValueError):
            level = 1
    level = max(1, min(int(level), 10))
    costs = UPGRADE_COSTS_TABLE.get(mapped) or UPGRADE_COSTS_TABLE.get(business.get("business_type")) or {}
    upg_city_ton = 0.0
    resources = {}
    res_ton = 0.0
    for lvl in range(2, level + 1):
        step = costs.get(lvl) or costs.get(str(lvl))
        if not step:
            continue
        upg_city_ton += _num(step.get("city")) / 1000.0
        res, qty = step.get("resource"), _num(step.get("qty"))
        if res and qty > 0:
            unit = await _resource_price_ton(db, res)
            r = resources.setdefault(res, {"qty": 0.0, "unit_ton": round(unit, 6), "ton": 0.0})
            r["qty"] += qty
            r["ton"] = round(r["qty"] * unit, 6)
            res_ton += qty * unit
    total = round(level1 + upg_city_ton + res_ton, 6)
    return {"total": total, "level": level, "cell_ton": round(cell, 6), "base_cost_ton": round(base_cost, 6),
            "level1_ton": round(level1, 6), "upgrades_city_ton": round(upg_city_ton, 6),
            "upgrades_resources_ton": round(res_ton, 6), "resources": resources}


async def compute_seizure_price(db, business: dict, level: int = None) -> float:
    """Frozen list price (TON) of a seized business — see seizure_price_breakdown."""
    return (await seizure_price_breakdown(db, business, level))["total"]


def _business_summary(business: dict) -> dict:
    mapped = BUSINESS_KEY_MAP.get(business.get("business_type"), business.get("business_type"))
    cfg = BUSINESSES.get(mapped) or BUSINESSES.get(business.get("business_type")) or {}
    return {
        "type": business.get("business_type"),
        "level": business.get("level", 1),
        "durability": business.get("durability", 0),
        "xp": business.get("xp", 0),
        "name": cfg.get("name", {}),
        "icon": cfg.get("icon", ""),
        "tier": cfg.get("tier", 1),
        "produces": cfg.get("produces", ""),
    }


async def seize_business(db, business: dict, reason: str) -> dict:
    """Repossess a business and force-list it under GRAM CITY. Idempotent."""
    business_id = business.get("id")
    if not business_id or business.get("is_seized"):
        return None
    # Бизнесы 0-го уровня (арендованные) НЕ изымаются со статусом «изъят».
    # Их жизненный цикл — только аренда: по истечении срока они удаляются
    # отовсюду (см. zero_lease._expire_zero_business), а не выставляются как «изъятые».
    if business.get("is_zero_business") or int(business.get("level", 1) or 0) == 0:
        return None

    plot = await db.plots.find_one({"id": business.get("plot_id")}, {"_id": 0})
    if not plot:
        plot = await db.plots.find_one({"business_id": business_id}, {"_id": 0})

    breakdown = await seizure_price_breakdown(db, {**business, "plot_id": (plot or {}).get("id") or business.get("plot_id")})
    price = breakdown["total"]
    former_owner = business.get("owner")
    former_owner_username = business.get("owner_username")
    city_id = (plot or {}).get("city_id") or (plot or {}).get("island_id") \
        or business.get("city_id") or business.get("island_id") or "ton_island"

    listing = {
        "id": str(uuid.uuid4()),
        "plot_id": (plot or {}).get("id") or business.get("plot_id"),
        "business_id": business_id,
        "city_id": city_id,
        "city_name": "GRAM Island",
        "x": (plot or {}).get("x", business.get("plot_x")),
        "y": (plot or {}).get("y", business.get("plot_y")),
        # Seller is the system, NOT the former owner.
        "seller_id": SEIZURE_SYSTEM_SELLER,
        "seller_user_id": SEIZURE_SYSTEM_SELLER,
        "seller_username": SEIZURE_SYSTEM_SELLER,
        "price": price,
        "business": _business_summary(business),
        "original_plot_price": (plot or {}).get("price_ton", (plot or {}).get("price", 0)),
        "price_breakdown": breakdown,
        # Seizure metadata
        "is_seized": True,
        "seizure_reason": reason,
        "seized_at": _now_iso(),
        "former_owner_id": former_owner,
        "former_owner_username": former_owner_username,
        "status": "active",
        "created_at": _now_iso(),
    }
    await db.land_listings.insert_one(listing.copy())

    await db.businesses.update_one({"id": business_id}, {"$set": {
        "is_seized": True,
        "seizure_reason": reason,
        "seized_at": listing["seized_at"],
        "seizure_price": price,
        "former_owner": former_owner,
        "on_sale": True,
        "listing_id": listing["id"],
        "status": "on_sale",
        "work_status": "seized",
        "is_active": False,
    }})

    if plot:
        await db.plots.update_one({"id": plot["id"]},
                                  {"$set": {"on_sale": True, "listing_id": listing["id"]}})

    # Уведомляем бывшего владельца о реальном изъятии с указанием причины
    # (только credit_default / durability_zero — задача пользователя).
    try:
        from core import atomic
        if atomic.active():
            atomic.later(_notify_seizure, db, former_owner, business, reason, price)
        else:
            await _notify_seizure(db, former_owner, business, reason, price)
    except Exception as e:
        logger.error(f"seize_business notify failed for {business_id}: {e}")

    logger.info(f"⚖️ SEIZED business {business_id} ({reason}) → listed under GRAM CITY at {price} GRAM")
    return listing


def _seized_biz_name(business: dict, lang: str) -> str:
    mapped = BUSINESS_KEY_MAP.get(business.get("business_type"), business.get("business_type"))
    cfg = BUSINESSES.get(mapped) or BUSINESSES.get(business.get("business_type")) or {}
    names = cfg.get("name", {}) or {}
    if isinstance(names, dict):
        return names.get(lang) or names.get("en") or names.get("ru") or (business.get("business_type") or "business")
    return str(names or business.get("business_type") or "business")


async def _notify_seizure(db, former_owner, business: dict, reason: str, price: float) -> None:
    """Локализованное уведомление бывшему владельцу о причине изъятия."""
    if not former_owner or reason not in ("credit_default", "durability_zero"):
        return
    user = await db.users.find_one(
        {"$or": [{"id": former_owner}, {"wallet_address": former_owner}, {"email": former_owner}]},
        {"_id": 0},
    )
    if not user:
        return
    from core.notify import notify_user
    from core.notif_i18n import user_lang
    lang = user_lang(user)
    key = "business_seized_credit" if reason == "credit_default" else "business_seized_durability"
    await notify_user(
        db, user, title=None, message=None,
        type_key="business_seized", priority="high",
        i18n_key=key,
        i18n_vars={"biz": _seized_biz_name(business, lang), "price": round(float(price or 0), 4)},
    )


async def process_seizures(db) -> dict:
    """Daily job: seize businesses dead 7d + collateral of defaulted credits."""
    seized_durability = 0
    seized_credit = 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=ZERO_DURABILITY_SEIZE_DAYS)

    # 1) Durability sat at 0 for >= 7 days
    async for biz in db.businesses.find({
        "is_seized": {"$ne": True},
        "zero_durability_since": {"$ne": None},
        # Бизнесы 0-го уровня (арендованные) НЕ изымаются со статусом «изъят»:
        # у них своя механика аренды — по истечении они просто удаляются отовсюду.
        "is_zero_business": {"$ne": True},
        "level": {"$ne": 0},
    }, {"_id": 0}):
        since = _parse_iso(biz.get("zero_durability_since"))
        if since and since <= cutoff and float(biz.get("durability", 0) or 0) <= 0:
            if await seize_business(db, biz, "durability_zero"):
                seized_durability += 1

    # 2) Credit default: overdue for CREDIT_DEFAULT_GRACE_DAYS with no payment at all (credit_in_default).
    #    Previously this used `next_payment_due`, which is set once at issuance and never moves — so EVERY
    #    credit older than 8 days was seized, even one the borrower was paying back every day.
    now = datetime.now(timezone.utc)
    async for credit in db.credits.find({
        "status": "overdue",
        "collateral_business_id": {"$ne": None},
    }, {"_id": 0}):
        if not credit_in_default(credit, now):
            continue
        if await seize_credit_collateral(db, credit):
            seized_credit += 1

    if seized_durability or seized_credit:
        logger.info(f"process_seizures: durability={seized_durability}, credit_default={seized_credit}")
    return {"seized_durability": seized_durability, "seized_credit": seized_credit}


# ─────────────────────── admin / support management ────────────────────────

async def list_seized(db) -> list:
    """Admin «Кредиты → Изъятые».

    Показываем ТОЛЬКО бизнесы, реально изъятые государством по двум причинам:
      • неуплата кредита (credit_default);
      • прочность держалась на 0 в течение 7 дней (durability_zero).

    Бизнесы 0-го уровня (арендованные) сюда НЕ попадают — у них своя механика
    аренды, они лишь стоят на Маркетплейсе, но не считаются «изъятыми».
    Изъятия за неактивность (inactivity) и любые иные причины здесь тоже не
    отображаются. Если бизнес вернули владельцу (return_seized → status
    'cancelled' / returned_to_owner), он тоже исчезает из списка."""
    out = []
    async for lst in db.land_listings.find(
        {
            "is_seized": True,
            "seizure_reason": {"$in": ["credit_default", "durability_zero"]},
            "is_zero_business": {"$ne": True},
            "returned_to_owner": {"$ne": True},
            "status": {"$ne": "cancelled"},
        },
        {"_id": 0},
    ).sort("seized_at", -1):
        # Двойная страховка: пропускаем листинги, чей бизнес по факту нулевого
        # уровня (на случай устаревших данных без флага is_zero_business).
        _b = lst.get("business") or {}
        try:
            _lvl = int(_b.get("level", 1)) if _b.get("level", 1) is not None else 1
        except (TypeError, ValueError):
            _lvl = 1
        if _b.get("is_zero_business") or _lvl == 0:
            continue
        biz = await db.businesses.find_one({"id": lst.get("business_id")}, {"_id": 0}) or {}
        out.append({
            "listing_id": lst.get("id"),
            "business_id": lst.get("business_id"),
            "business": lst.get("business") or _business_summary(biz),
            "business_full": {k: v for k, v in biz.items()
                              if k not in ("_id",)} if biz else None,
            "seizure_reason": lst.get("seizure_reason"),
            "seized_at": lst.get("seized_at") or lst.get("created_at"),
            "price": lst.get("price"),
            "price_breakdown": lst.get("price_breakdown"),
            "price_manual": bool(lst.get("price_manual")),
            "status": lst.get("status"),
            "former_owner_id": lst.get("former_owner_id"),
            "former_owner_username": lst.get("former_owner_username"),
            "buyer_id": lst.get("buyer_id"),
            "buyer_username": lst.get("buyer_username"),
            "sold_at": lst.get("sold_at"),
            "credit_id": lst.get("credit_id"),
            "x": lst.get("x"), "y": lst.get("y"),
            "plot_id": lst.get("plot_id"),
            "sold": lst.get("status") == "sold",
        })
    return out


async def set_seized_price(db, listing_id: str, price: float) -> dict:
    """Admin/support edits the resale price of a not-yet-sold seized business."""
    lst = await db.land_listings.find_one({"id": listing_id, "is_seized": True}, {"_id": 0})
    if not lst:
        return {"ok": False, "reason": "not_found"}
    if lst.get("status") != "active":
        return {"ok": False, "reason": "already_sold"}
    price = round(float(price), 6)
    if price <= 0:
        return {"ok": False, "reason": "invalid_price"}
    upd = {"price": price, "price_manual": True}
    if lst.get("seller_receives") is not None:              # inactivity listings carry it: the buyout pays it out
        upd.update({"original_price": price,
                    "seller_receives": round(max(0.0, price - _num(lst.get("tax_amount"))), 6)})
    await db.land_listings.update_one({"id": listing_id}, {"$set": upd})
    await db.businesses.update_one({"id": lst.get("business_id")}, {"$set": {"seizure_price": price}})
    return {"ok": True, "price": price}


async def return_seized(db, listing_id: str) -> dict:
    """Cancel a seized listing and return the business to its former owner
    (only if not sold). Clears all seizure flags and restores durability."""
    lst = await db.land_listings.find_one({"id": listing_id, "is_seized": True}, {"_id": 0})
    if not lst:
        return {"ok": False, "reason": "not_found"}
    if lst.get("status") != "active":
        return {"ok": False, "reason": "already_sold"}
    business_id = lst.get("business_id")
    former = lst.get("former_owner_id")
    await db.land_listings.update_one({"id": listing_id},
                                      {"$set": {"status": "cancelled",
                                                "cancelled_at": _now_iso(),
                                                "returned_to_owner": True}})
    await db.businesses.update_one({"id": business_id}, {
        "$set": {"owner": former, "durability": 100, "work_status": "idle",
                 "work_status_reason": None, "is_active": True, "status": "active",
                 "is_seized": False, "zero_durability_since": None},
        "$unset": {"on_sale": "", "listing_id": "", "seizure_reason": "",
                   "seized_at": "", "seizure_price": "", "former_owner": ""},
    })
    plot_id = lst.get("plot_id")
    if plot_id:
        await db.plots.update_one({"id": plot_id}, {"$unset": {"on_sale": "", "listing_id": ""}})
    return {"ok": True, "business_id": business_id, "returned_to": former}
