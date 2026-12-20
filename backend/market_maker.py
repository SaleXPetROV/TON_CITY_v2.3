"""GRAM City — the City Market (system market maker).

A safety net for a thin market, not a competitor to players: it buys BELOW
and sells ABOVE the table price, so players always do better trading with
each other and the City Market only steps in when no player deal happens.
It is shown to players honestly as «Городской рынок» / "City Market".

Buy side (every cycle) — the rule depends on WHO sells, because level-0
players cannot choose a price (their lots use the fixed system price,
core/pricing.py) while level 1+ players type their own:
    • newbie lot      — the seller's FIRST sale, up to `newbie_max_units`, at
                        a price <= their system price, after `newbie_delay_min`
                        (the «Sell a resource» newbie step never gets stuck);
    • auto-price lot  — a seller with ONLY level-0 businesses: any later lot is
                        bought at its system price after `auto_price_delay_min`.
                        Paid to the bonus balance, so it costs no real money;
    • cheap lot       — a seller with a level 1+ business (sets own price): a
                        lot older than `min_lot_age_min` priced at or below the
                        City Market buy price is bought, paid to the real balance.
    (A player never owns level-0 and level 1+ businesses at the same time:
    level-0 owners cannot buy businesses, level 1+ owners cannot claim level 0.)

Prices (admin)
    The reference is the STATIC table price of each resource (business_config).
    buy  = table price − buy_discount_pct %   (or the admin's manual price)
    sell = table price + sell_markup_pct %    (or the admin's manual price)
    The buy price must stay below the sell price.
    Seller economics (tax, credits, referral split, tax haven, treasury) are
    exactly the normal ones — server._admin_buyout_apply_sale is reused.
    Payout rule (owner's decision): REAL balance if the seller owns a level 1+
    business, BONUS otherwise (zero_business.city_market_payout_is_real).

Sell side (every cycle)
    Everything the City Market bought is put up for sale automatically — one
    lot per resource holding the WHOLE stock, at the sell price. Nothing is
    created from thin air: it only resells what it bought.

Switches & limits (all in the admin)
    «Выкуп у новичков» (on by default) and «Выкуп за реальные деньги» (off by
    default, needs a daily budget); daily bonus cap for all newbies and per
    newbie; per-player caps (accounts on one device count as one player); stock
    cap per resource; max share of one player in a day's buys. Everything is
    journaled in `mm_trades`.
"""
from __future__ import annotations

import logging
import statistics
import uuid
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

logger = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))
CITY_MARKET_ID = "CITY_MARKET"
CITY_MARKET_NAME = "City Market"          # the UI shows a localized name (is_city_market flag)
TIER1_DEFAULT = ["energy", "biomass", "quartz", "cu", "traffic", "cooling", "scrap"]

DEFAULT_CONFIG: Dict[str, Any] = {
    "newbie_buy_enabled": True,       # buy lots of level-0 sellers (bonus payout, no real money)
    "real_buy_enabled": False,        # buy lots of level 1+ sellers (real payout, needs a budget)
    "daily_budget_ton": 0.0,          # real-money budget per MSK day (admin sets it)
    "bonus_daily_cap_city": 20000,    # all bonus payouts of the City Market per day ($CITY)
    "per_newbie_daily_cap_city": 500, # bonus payouts to ONE newbie (device group) per day ($CITY)
    "buy_discount_pct": 30,           # buy price  = table price − 30 % (unless overridden per resource)
    "sell_markup_pct": 30,            # sell price = table price + 30 % (unless overridden per resource)
    "min_lot_age_min": 30,            # a player lot must wait this long first
    "player_daily_cap_ton": 1.0,      # per level 1+ player (device group) per day — real-money buys only
    "player_daily_cap_units": 500,
    "inventory_cap_ton": 1000.0,      # value of the stock per resource (GRAM at cost): upper bound of the target
    # Stock target per resource (M18) = max(floor, daily demand × cover days, active sellers × units per seller),
    # never above the hard ceiling nor what the budget can pay for (see stock_target()).
    "inventory_cap_units": 1000,      # floor of the stock target per resource
    "inventory_max_units": 50000,     # hard ceiling of the stock target per resource
    "stock_cover_days": 2.0,          # the stock covers this many days of the City's sales of the resource
    "stock_units_per_seller": 50,     # each player with an active lot of the resource adds this much room
    "demand_window_days": 7,          # daily demand = the City's sales over this many days / days
    "max_player_share_pct": 20,       # one player's max share of a day's buys
    "share_rule_newbies": False,      # the share rule also for level-0 sellers (bonus payouts); off = level 1+ only
    "share_min_volume_ton": 1.0,      # share rule applies once the day passes this volume
    "newbie_max_units": 10,           # first-sale guarantee: up to N units
    "newbie_delay_min": 2,
    "auto_price_delay_min": 30,       # later lots of level-0 sellers: bought after N minutes
    "sell_enabled": True,             # everything bought is put up for sale automatically
    # The switch controls waiting time only. Funding and player caps are mandatory.
    "player_limits_enabled": False,
    "buy_resources": TIER1_DEFAULT,   # resource types the City Market BUYS from players
    "sell_resources": TIER1_DEFAULT,  # resource types it SELLS from its stock
}
LIST_KEYS = ("buy_resources", "sell_resources")
# per-resource manual prices in $CITY: {"energy": {"buy_city": 2.0, "sell_city": 4.5}}
OVERRIDES_KEY = "price_overrides"
# per-resource daily buy volume (units per MSK day): {"energy": 5000}. No entry = no limit of its own (the stock cap,
# the budget and the per-player caps still apply); 0 = the City buys none of it today.
DAILY_UNITS_KEY = "daily_buy_units"
NUM_KEYS = {k for k, v in DEFAULT_CONFIG.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
BOOL_KEYS = {k for k, v in DEFAULT_CONFIG.items() if isinstance(v, bool)}

ApplySale = Callable[..., Awaitable[Dict[str, Any]]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day(dt: Optional[datetime] = None) -> str:
    return (dt or _now()).astimezone(MSK).date().isoformat()


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _base_ton(resource: str) -> float:
    from business_config import RESOURCE_TYPES
    return float((RESOURCE_TYPES.get(resource) or {}).get("base_price", 0) or 0) / 1000.0


# ───────────────────────────── config ─────────────────────────────
async def get_config(db) -> Dict[str, Any]:
    from core import atomic
    if atomic.active():
        return await _load_config(db)
    from core.ttl_cache import cached
    import copy
    return copy.deepcopy(await cached(f"cfg:market_maker:{id(db)}", 30, lambda: _load_config(db), owner=db))


async def _load_config(db) -> Dict[str, Any]:
    doc = await db.admin_settings.find_one({"type": "market_maker"}, {"_id": 0}) or {}
    cfg = {**DEFAULT_CONFIG, **{k: v for k, v in doc.items() if k in DEFAULT_CONFIG}}
    cfg[OVERRIDES_KEY] = dict(doc.get(OVERRIDES_KEY) or {})
    cfg[DAILY_UNITS_KEY] = {k: int(v) for k, v in (doc.get(DAILY_UNITS_KEY) or {}).items()}
    # older settings stored "price as % of table" and one master switch
    if "buy_discount_pct" not in doc and "buy_price_pct" in doc:
        cfg["buy_discount_pct"] = max(0, 100 - int(doc["buy_price_pct"]))
    if "sell_markup_pct" not in doc and "sell_price_pct" in doc:
        cfg["sell_markup_pct"] = max(0, int(doc["sell_price_pct"]) - 100)
    if "real_buy_enabled" not in doc and doc.get("enabled") is True:
        cfg["real_buy_enabled"] = True
    # older settings had one shared "resources" list
    if "resources" in doc:
        for k in LIST_KEYS:
            if k not in doc:
                cfg[k] = list(doc["resources"])
    return cfg


async def save_config(db, patch: Dict[str, Any]) -> Dict[str, Any]:
    from business_config import RESOURCE_TYPES
    clean: Dict[str, Any] = {}
    for k, v in (patch or {}).items():
        if k in BOOL_KEYS:
            clean[k] = bool(v)
        elif k in NUM_KEYS:
            try:
                fv = float(v)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{k} must be a number")
            if not math.isfinite(fv) or fv < 0:
                raise HTTPException(status_code=400, detail=f"{k} must be >= 0")
            if k == "buy_discount_pct" and fv >= 100:
                raise HTTPException(status_code=400, detail="buy_discount_pct must be < 100")
            if k == "max_player_share_pct" and fv > 100:
                raise HTTPException(status_code=400, detail="max_player_share_pct must be <= 100")
            clean[k] = fv if isinstance(DEFAULT_CONFIG[k], float) else int(fv)
        elif k == OVERRIDES_KEY:
            if not isinstance(v, dict):
                raise HTTPException(status_code=400, detail="price_overrides must be an object")
            ov = {}
            for rid, pr in v.items():
                if rid not in RESOURCE_TYPES or not isinstance(pr, dict):
                    raise HTTPException(status_code=400, detail=f"Unknown resource {rid}")
                row = {}
                for side in ("buy_city", "sell_city"):
                    val = pr.get(side)
                    if val in (None, ""):
                        continue
                    try:
                        fval = float(val)
                    except (TypeError, ValueError):
                        raise HTTPException(status_code=400, detail=f"{rid}.{side} must be a number")
                    if not math.isfinite(fval) or fval <= 0:
                        raise HTTPException(status_code=400, detail=f"{rid}.{side} must be > 0")
                    row[side] = round(fval, 6)
                if row:
                    ov[rid] = row
            clean[k] = ov
        elif k == DAILY_UNITS_KEY:
            if not isinstance(v, dict):
                raise HTTPException(status_code=400, detail="daily_buy_units must be an object")
            du = {}
            for rid, n in v.items():
                if rid not in RESOURCE_TYPES:
                    raise HTTPException(status_code=400, detail=f"Unknown resource {rid}")
                if n in (None, ""):
                    continue
                try:
                    iv = int(float(n))
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"{rid}: объём выкупа в сутки должен быть числом")
                if iv < 0:
                    raise HTTPException(status_code=400, detail=f"{rid}: объём выкупа в сутки не может быть меньше 0")
                du[rid] = iv
            clean[k] = du
        elif k in LIST_KEYS:
            if not isinstance(v, list) or any(r not in RESOURCE_TYPES for r in v):
                raise HTTPException(status_code=400, detail=f"{k} must be a list of known resource ids")
            clean[k] = list(dict.fromkeys(v))
        else:
            raise HTTPException(status_code=400, detail=f"Unknown setting {k}")
    if clean.get("real_buy_enabled") is True or clean.get("newbie_buy_enabled") is True:
        clean["enabled_at"] = _now().isoformat()
    # never let the city buy for more than it sells (players could loop money through it)
    merged = {**(await get_config(db)), **clean}
    for rid in set(merged["buy_resources"]) | set(merged["sell_resources"]):
        b, sl = prices_city(merged, rid)
        if b >= sl:
            raise HTTPException(status_code=400,
                                detail=f"{rid}: цена выкупа ({b}) должна быть ниже цены продажи ({sl})")
    await db.admin_settings.update_one({"type": "market_maker"}, {"$set": {"type": "market_maker", **clean}}, upsert=True)
    from core.ttl_cache import invalidate
    invalidate("cfg:market_maker")
    return await get_config(db)


def base_city(resource: str) -> float:
    """The STATIC reference price of a resource ($CITY/unit, business_config)."""
    from business_config import RESOURCE_TYPES
    return float((RESOURCE_TYPES.get(resource) or {}).get("base_price", 0) or 0)


def _half_up(x: float, d: int) -> float:
    """Round half up (as the app does: 72.25 → 72.3), not Python's banker's / binary rounding."""
    import math
    m = 10 ** d
    return math.floor(float(x) * m + 0.5 + 1e-7) / m


# Tier 1 is traded per unit like tiers 2–3, any number of units in a lot (the price per unit to hundredths).
# (It used to be at least 10 units; kept as a constant so every check reads one place.)
TIER1_MIN_LOT = 1


def price_precision(resource: str) -> tuple:
    """(units per shown price, decimals): every price is per unit — tier 1 to 0.01 $CITY (a unit costs ~3 $CITY),
    tier 2 and 3 to 0.1."""
    from business_config import RESOURCE_TYPES
    return (1, 2) if int((RESOURCE_TYPES.get(resource) or {}).get("tier", 1) or 1) == 1 else (1, 1)


def at_or_below_city_price(price_ton: float, buy_city: float, resource: str) -> bool:
    """Is the lot priced at or below the City Market buy price — at the precision the PLAYER sees and types?
    Tier 1: the price per unit to hundredths (2.80); tier 2 and 3: the price per unit to tenths (72.3).
    A buy price with more digits (2.8047 → «2.80», 72.25 → «72.3») must not turn the lot the player priced
    exactly at the shown city price into «too expensive»."""
    k, d = price_precision(resource)
    return _half_up(float(price_ton) * 1000.0 * k, d) <= _half_up(float(buy_city) * k, d) + 1e-9


def prices_city(cfg: Dict[str, Any], resource: str) -> tuple:
    """(buy, sell) prices of the City Market in $CITY per unit: computed from the
    static table price and the admin percentages, or the admin's manual price."""
    base = base_city(resource)
    ov = (cfg.get(OVERRIDES_KEY) or {}).get(resource) or {}
    buy = ov.get("buy_city") or round(base * (100 - float(cfg["buy_discount_pct"])) / 100.0, 4)
    sell = ov.get("sell_city") or round(base * (100 + float(cfg["sell_markup_pct"])) / 100.0, 4)
    return float(buy), float(sell)


# ───────────────────────────── daily counters / stock ─────────────────────────────
async def _daily(db, day: Optional[str] = None) -> Dict[str, Any]:
    day = day or _day()
    doc = await db.mm_daily.find_one({"day": day}, {"_id": 0})
    return doc or {"day": day, "real_spent_ton": 0.0, "bonus_spent_ton": 0.0,
                   "bought_ton": 0.0, "bought_units": 0, "sold_ton": 0.0, "sold_units": 0,
                   "groups": {}, "skipped_share": 0, "budget_exhausted": False}


async def _inc_daily(db, inc: Dict[str, Any], set_: Optional[Dict[str, Any]] = None) -> None:
    upd: Dict[str, Any] = {"$inc": inc, "$setOnInsert": {"day": _day()}}
    if set_:
        upd["$set"] = set_
    await db.mm_daily.update_one({"day": _day()}, upd, upsert=True)


async def stock(db) -> Dict[str, Dict[str, float]]:
    rows = await db.mm_inventory.find({}, {"_id": 0}).to_list(500)
    return {r["resource"]: r for r in rows}


async def _stock_add(db, resource: str, units: int, cost_ton: float) -> None:
    await db.mm_inventory.update_one({"resource": resource},
                                     {"$inc": {"amount": units, "cost_ton": cost_ton},
                                      "$setOnInsert": {"resource": resource}}, upsert=True)


async def _stock_remove(db, resource: str, units: int) -> None:
    row = await db.mm_inventory.find_one({"resource": resource}, {"_id": 0}) or {}
    have = int(row.get("amount", 0) or 0)
    take = min(have, int(units))
    if take <= 0:
        return
    cost = float(row.get("cost_ton", 0) or 0)
    cost_out = cost * take / have if have else 0.0
    await db.mm_inventory.update_one({"resource": resource, "amount": {"$gte": take}},
                                     {"$inc": {"amount": -take, "cost_ton": -cost_out}})


async def stock_writeoff(db, resource: str, units: int, admin: str = "", reason: str = "") -> Dict[str, Any]:
    """The admin REDUCES the city's stock of a resource bought from players (nothing is ever added this way).
    The city's lot on the market shrinks first (so nobody can buy units that are being written off), then the stock;
    the cost of the written-off part leaves the stock value proportionally. Journaled in `mm_writeoffs`."""
    from business_config import RESOURCE_TYPES
    if resource not in RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail="Неизвестный ресурс")
    try:
        units = int(units)
    except (TypeError, ValueError):
        units = 0
    if units <= 0:
        raise HTTPException(status_code=400, detail="Укажите, сколько единиц списать (больше 0)")
    row = await db.mm_inventory.find_one({"resource": resource}, {"_id": 0}) or {}
    have = int(row.get("amount", 0) or 0)
    take = min(have, units)
    if take <= 0:
        raise HTTPException(status_code=400, detail="У города нет этого ресурса")
    # 1) the city's lot: take the units off it first
    lot = await db.market_listings.find_one({"seller_id": CITY_MARKET_ID, "status": "active", "resource_type": resource},
                                            {"_id": 0})
    if lot:
        left_on_lot = max(0, int(lot.get("amount") or 0) - take)
        price = float(lot.get("price_per_unit") or 0)
        if left_on_lot <= 0:
            await db.market_listings.update_one({"id": lot["id"], "status": "active"}, {"$set": {"status": "cancelled"}})
        else:
            await db.market_listings.update_one({"id": lot["id"], "status": "active"}, {"$set": {
                "amount": left_on_lot, "total_price": round(left_on_lot * price, 6)}})
    # 2) the stock (atomic: only if the units are still there)
    cost = float(row.get("cost_ton", 0) or 0)
    cost_out = round(cost * take / have, 6) if have else 0.0
    r = await db.mm_inventory.update_one({"resource": resource, "amount": {"$gte": take}},
                                         {"$inc": {"amount": -take, "cost_ton": -cost_out}})
    if not r.modified_count:
        await run_sell_side(db)                       # put the lot back in line with the stock
        raise HTTPException(status_code=409, detail="Запас изменился во время списания — обновите и повторите")
    await db.mm_writeoffs.insert_one({"id": str(uuid.uuid4()), "resource": resource, "units": take,
                                      "requested": units, "cost_ton": cost_out, "admin": admin,
                                      "reason": (reason or "")[:200], "ts": _now().isoformat()})
    await run_sell_side(db)                           # the lot = the stock again
    logger.info(f"🏙 City Market stock write-off: {resource} -{take} by {admin}")
    return {"ok": True, "resource": resource, "removed": take, "left": have - take}


# ───────────────────────────── players ─────────────────────────────
async def _seller_user(db, listing: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    sid = listing.get("seller_id") or listing.get("seller_user_id")
    if not sid:
        return None
    return await db.users.find_one({"$or": [{"id": sid}, {"wallet_address": sid}]}, {"_id": 0}) \
        or (await db.users.find_one({"email": listing.get("seller_email")}, {"_id": 0}) if listing.get("seller_email") else None)


async def device_group(db, uid: str, cache: Dict[str, str]) -> str:
    """Accounts sharing a device fingerprint count as ONE player for the caps."""
    if uid in cache:
        return cache[uid]
    visitors = await db.fingerprints.distinct("visitor_id", {"user_id": uid, "visitor_id": {"$ne": None}})
    members = {uid}
    if visitors:
        members |= set(await db.fingerprints.distinct("user_id", {"visitor_id": {"$in": visitors}}))
    try:                                   # + the same app storage on one device (device_watch.py, the strong mark)
        import device_watch as _dw
        members |= await _dw.same_device_users(db, uid)
    except Exception:  # noqa: BLE001
        pass
    gid = min(m for m in members if m)
    for m in members:
        cache[m] = gid
    return gid


async def _is_first_sale(db, user: Dict[str, Any]) -> bool:
    """The seller never sold anything before (to anybody)."""
    keys = [k for k in (user.get("id"), user.get("wallet_address"), user.get("email")) if k]
    if await db.transactions.count_documents({"tx_type": "market_purchase", "seller_id": {"$in": keys}}, limit=1):
        return False
    if await db.mm_trades.count_documents({"side": "buy", "user_id": user.get("id")}, limit=1):
        return False
    return True


async def payout_target(db, user: Dict[str, Any]) -> str:
    import zero_business as zb
    keys = {user.get("id"), user.get("wallet_address"), user.get("email"), user.get("username")} - {None, ""}
    return "real" if await zb.city_market_payout_is_real(db, keys) else "bonus"


def is_tier1(resource: str) -> bool:
    try:
        from business_config import RESOURCE_TYPES
        return int((RESOURCE_TYPES.get(resource) or {}).get("tier", 1)) == 1
    except Exception:
        return resource in TIER1_DEFAULT


TAIL_TEXT = {
    "title": {"ru": "📦 Остаток лота вернулся на склад", "en": "📦 Lot remainder returned to your warehouse",
              "es": "📦 El resto del lote volvió a tu almacén", "zh": "📦 剩余商品已退回仓库",
              "fr": "📦 Le reste du lot est revenu dans votre entrepôt", "de": "📦 Restmenge zurück im Lager",
              "ja": "📦 出品の残りが倉庫に戻りました", "ko": "📦 남은 물량이 창고로 돌아왔습니다", "id": "📦 Sisa lot kembali ke gudang"},
    "body": {"ru": "{n} ед. «{res}» вернули на склад: ресурсы первого эшелона продаются только десятками, такой остаток никто не мог купить.",
             "en": "{n} units of «{res}» went back to your warehouse: tier-1 resources trade only in tens, so nobody could buy this remainder.",
             "es": "{n} ud. de «{res}» volvieron a tu almacén: los recursos de nivel 1 se venden solo de diez en diez y nadie podía comprar ese resto.",
             "zh": "{n} 单位「{res}」已退回仓库：一级资源只能按 10 的倍数交易，这部分剩余无人能买。",
             "fr": "{n} u. de « {res} » sont revenues dans votre entrepôt : les ressources de niveau 1 se vendent par dizaines, personne ne pouvait acheter ce reste.",
             "de": "{n} Einh. «{res}» sind zurück im Lager: Stufe-1-Ressourcen werden nur in Zehnern gehandelt, diesen Rest konnte niemand kaufen.",
             "ja": "「{res}」{n} 単位を倉庫に戻しました。第1階層の資源は10単位ごとにしか取引できず、この残りは誰も購入できませんでした。",
             "ko": "「{res}」 {n}개가 창고로 돌아왔습니다. 1단계 자원은 10개 단위로만 거래되어 이 남은 물량은 아무도 살 수 없었습니다.",
             "id": "{n} unit «{res}» kembali ke gudang: sumber daya tingkat 1 hanya diperdagangkan per sepuluh, jadi sisa ini tidak bisa dibeli siapa pun."},
}


async def fix_tier1_tails(db) -> int:
    """Kept for old deployments: tier 1 used to trade only in tens, so a tail under 10 could never be bought.
    Now any number of units can be bought — there is nothing to fix."""
    return 0
    fixed = 0
    async for lst in db.market_listings.find({"status": "active"}, {"_id": 0}).limit(5000):
        res = lst.get("resource_type") or ""
        amount = int(lst.get("amount") or 0)
        if not is_tier1(res) or amount % 10 == 0 or lst.get("seller_id") in (CITY_MARKET_ID, "BOT_ADMIN"):
            continue
        tail = amount % 10
        keep = amount - tail
        q = {"id": lst["id"], "status": "active", "amount": amount}
        price = float(lst.get("price_per_unit") or 0)
        upd = {"$set": {"amount": keep, "total_price": round(keep * price, 6)}} if keep > 0 else \
              {"$set": {"amount": 0, "status": "cancelled", "cancelled_at": _now().isoformat(), "cancel_reason": "tier1_tail"}}
        r = await db.market_listings.update_one(q, upd)
        if not getattr(r, "modified_count", 0):
            continue
        seller = await _seller_user(db, lst)
        if not seller:
            continue
        await db.users.update_one({"id": seller["id"]}, {"$inc": {f"resources.{res}": tail}})
        fixed += 1
        try:
            from core.notif_i18n import user_lang
            from core.chest_notify import resource_name
            from core.notify import notify_user
            lang = user_lang(seller)
            rname = await resource_name(db, res, lang)
            await notify_user(db, seller, title=TAIL_TEXT["title"].get(lang) or TAIL_TEXT["title"]["en"],
                              message=(TAIL_TEXT["body"].get(lang) or TAIL_TEXT["body"]["en"]).format(n=tail, res=rname),
                              type_key="market_tail_returned", priority="info", pretranslated=True)
        except Exception as e:
            logger.warning(f"tier1 tail notify failed: {e}")
    return fixed


async def buy_quote(db, seller: Dict[str, Any], resource: str) -> Dict[str, Any]:
    """«Торговля», the sell form: does the City Market buy this resource from this player, at what price per unit
    ($CITY) and how long after the lot goes up. The same rules as seller_hints / run_buy_side.
    {on: True, price_city, delay_min, target} or {on: False, code: resource | off | real_off}."""
    cfg = await get_config(db)
    if resource not in cfg["buy_resources"]:
        return {"on": False, "code": "resource"}
    target = await payout_target(db, seller)
    # one buy price for everybody: the admin's «Цена выкупа» of the resource (owner, 15 Nov 2026); only the payout
    # differs — bonus for level-0 sellers, real money for level 1+
    price, _ = prices_city(cfg, resource)
    if target == "bonus":
        if not cfg["newbie_buy_enabled"]:
            return {"on": False, "code": "off"}
        delay = float(cfg["newbie_delay_min"] if await _is_first_sale(db, seller) else cfg["auto_price_delay_min"])
    else:
        if not cfg["real_buy_enabled"] or float(cfg["daily_budget_ton"]) <= 0:
            return {"on": False, "code": "real_off"}
        delay = float(cfg["min_lot_age_min"])
    left = await units_left_today(db, cfg, resource)
    if left <= 0:
        return {"on": False, "code": "day_done", "daily_units": (cfg[DAILY_UNITS_KEY] or {}).get(resource)}
    # …and what it may still buy from THIS player today (his caps, the budget, the share rule): the book shows only
    # what a sale would really get — a bid that would not fill must not be shown (it looked like «выкуп отвалился»)
    if left > 0:
        mine = await seller_units_now(db, cfg, seller, target, resource, price / 1000.0)
        if mine["units"] <= 0:
            return {"on": False, "code": mine["code"], "detail": mine.get("detail")}
        left = min(left, mine["units"])
    k, d = price_precision(resource)
    return {"on": True, "price_city": round(_half_up(price * k, d) / k, 2), "price_ton": price / 1000.0,
            "delay_min": int(delay + 0.999), "target": target, "units_left": left, "daily_units": (cfg[DAILY_UNITS_KEY] or {}).get(resource)}


async def seller_units_now(db, cfg: Dict[str, Any], seller: Dict[str, Any], target: str, resource: str,
                           price_ton: float, daily: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """How many units the City Market would buy from this seller right now at `price_ton` per unit — the same caps as
    run_buy_side (per player / device group, the real budget or the bonus caps, the share of the day). {units, code}."""
    if price_ton <= 0:
        return {"units": 0, "code": "price"}
    daily = daily or await _daily(db)
    gid = await device_group(db, seller["id"], {})
    g = (daily.get("groups") or {}).get(gid, {}) or {}
    units = int(cfg["player_daily_cap_units"]) - int(g.get("units", 0) or 0)
    if target == "real":
        units = min(units, int((float(cfg["player_daily_cap_ton"]) - (float(g.get("ton", 0) or 0) - float(g.get("bonus_ton", 0) or 0)) + 1e-9) // price_ton))
        left = max(0.0, float(cfg["daily_budget_ton"]) - float(daily.get("real_spent_ton", 0) or 0))
    else:
        left = max(0.0, float(cfg["bonus_daily_cap_city"]) / 1000.0 - float(daily.get("bonus_spent_ton", 0) or 0))
        left = min(left, max(0.0, float(cfg["per_newbie_daily_cap_city"]) / 1000.0 - float(g.get("bonus_ton", 0) or 0)))
    if left < price_ton:
        return {"units": 0, "code": "budget", "detail": "Исчерпан дневной бюджет / лимит выплат."}
    units = min(units, int((left + 1e-9) // price_ton))
    if units <= 0:
        return {"units": 0, "code": "player_cap", "detail": "Исчерпан дневной лимит на игрока."}
    # the share of the day (does not apply to newbies unless the admin says so)
    if target == "real" or cfg.get("share_rule_newbies"):
        day_total = float(daily.get("bought_ton", 0) or 0)
        gt = float(g.get("ton", 0) or 0)

        def ok(u: int) -> bool:
            cost = u * price_ton
            vol = day_total + cost
            return vol < float(cfg["share_min_volume_ton"]) or (gt + cost) / vol * 100.0 <= float(cfg["max_player_share_pct"])
        if not ok(units):
            lo, hi = 0, units                                   # the biggest amount the rule still allows
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if ok(mid):
                    lo = mid
                else:
                    hi = mid - 1
            units = lo
            if units <= 0:
                return {"units": 0, "code": "player_share", "detail": "Доля игрока в выкупе дня достигла лимита."}
    return {"units": int(units), "code": "ok"}


# ───────────────────────────── stock target (M18) ─────────────────────────────
PLAYER_LOTS = {"status": "active", "is_bot": {"$ne": True}, "tutorial": {"$ne": True},
               "seller_id": {"$nin": ["BOT_ADMIN", CITY_MARKET_ID]}}


def _plain(db):
    """The database outside the trade transaction (motor resolves unknown attributes to collections)."""
    from core import atomic
    return db.source if isinstance(db, atomic.Database) else db


async def _market_stats(db, resources: List[str], window: int) -> Dict[str, Dict[str, float]]:
    """{resource: {demand: City sales per day over `window` days, sellers: players with an active lot}}.
    Read outside any trade transaction: the target is a soft limit, money checks stay inside the transaction."""
    base = _plain(db)
    since = (_now() - timedelta(days=window)).isoformat()
    out: Dict[str, Dict[str, float]] = {r: {"demand": 0.0, "sellers": 0} for r in resources}
    async for row in base.mm_trades.aggregate([
            {"$match": {"side": "sell", "resource": {"$in": resources}, "ts": {"$gte": since}}},
            {"$group": {"_id": "$resource", "units": {"$sum": "$units"}}}]):
        out[row["_id"]]["demand"] = float(row.get("units") or 0) / window
    async for row in base.market_listings.aggregate([
            {"$match": {**PLAYER_LOTS, "resource_type": {"$in": resources}}},
            {"$group": {"_id": {"r": "$resource_type", "s": "$seller_id"}}},
            {"$group": {"_id": "$_id.r", "n": {"$sum": 1}}}]):
        out[row["_id"]]["sellers"] = int(row.get("n") or 0)
    return out


def stock_target(cfg: Dict[str, Any], resource: str, demand: float, sellers: int) -> Dict[str, Any]:
    """How much of `resource` the City Market may hold: scales with the City's daily sales and the number of active
    sellers, bounded by the hard ceiling, the stock value cap and what `cover days` of the daily budgets can buy."""
    floor = int(cfg["inventory_cap_units"])
    cover = float(cfg["stock_cover_days"])
    scaled = max(floor, int(demand * cover), int(sellers) * int(cfg["stock_units_per_seller"]))
    ceiling = int(cfg["inventory_max_units"])
    price = prices_city(cfg, resource)[0] / 1000.0
    if price > 0:
        money = (float(cfg["daily_budget_ton"]) + float(cfg["bonus_daily_cap_city"]) / 1000.0) * max(1.0, cover)
        ceiling = min(ceiling, int(money / price + 1e-9), int(float(cfg["inventory_cap_ton"]) / price + 1e-9))
    return {"target": max(floor, min(scaled, ceiling)), "floor": floor, "ceiling": ceiling,
            "demand_per_day": round(demand, 2), "sellers": int(sellers)}


async def stock_targets(db, cfg: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    from core.ttl_cache import cached
    resources = sorted(set(cfg["buy_resources"]) | set(cfg["sell_resources"]))
    window = max(1, int(cfg.get("demand_window_days") or 7))
    base = _plain(db)
    stats = await cached(f"mm:stats:{id(base)}:{window}:{','.join(resources)}", 60,
                         lambda: _market_stats(db, resources, window), owner=base)
    return {r: stock_target(cfg, r, stats[r]["demand"], stats[r]["sellers"]) for r in resources}


async def stock_cap(db, cfg: Dict[str, Any], resource: str,
                    targets: Optional[Dict[str, Dict[str, Any]]] = None) -> int:
    targets = targets if targets is not None else await stock_targets(db, cfg)
    row = targets.get(resource)
    return int(row["target"]) if row else int(cfg["inventory_cap_units"])


async def units_left_today(db, cfg: Dict[str, Any], resource: str, daily: Optional[Dict[str, Any]] = None) -> int:
    """How many more units of `resource` the City Market can buy today: its daily volume (admin) minus what it bought
    today, and never more than the room left under its stock cap."""
    daily = daily or await _daily(db)
    inv = await stock(db)
    room = await stock_cap(db, cfg, resource) - int((inv.get(resource) or {}).get("amount", 0) or 0)
    lim = (cfg.get(DAILY_UNITS_KEY) or {}).get(resource)
    if lim is not None:
        room = min(room, int(lim) - int((daily.get("res_units") or {}).get(resource, 0) or 0))
    return max(0, room)


async def seller_hints(db, seller: Dict[str, Any], lots: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """For «My lots»: will the City Market buy each lot, and when? listing_id → {state, eta_min?, code, price_city?}.
    state: soon (next cycle, ≤ 5 min) · wait (eta_min) · later (a daily limit — tomorrow) · never (code says why)."""
    out: Dict[str, Dict[str, Any]] = {}
    if not lots:
        return out
    cfg = await get_config(db)
    target = await payout_target(db, seller)
    inv = await stock(db)
    daily = await _daily(db)
    gid = await device_group(db, seller["id"], {})
    g = (daily.get("groups") or {}).get(gid, {}) or {}
    targets = await stock_targets(db, cfg)
    from core.pricing import level0_price_ton
    first = None
    now = _now()
    for lst in lots:
        res = lst.get("resource_type") or ""
        price = float(lst.get("price_per_unit") or 0)
        created = _parse(lst.get("created_at"))
        age = (now - created).total_seconds() / 60.0 if created else 0.0
        h: Dict[str, Any]
        if res not in cfg["buy_resources"]:
            h = {"state": "never", "code": "resource"}
        elif target == "bonus":
            buy_city, _ = prices_city(cfg, res)
            if not cfg["newbie_buy_enabled"]:
                h = {"state": "never", "code": "off"}
            elif not at_or_below_city_price(price, buy_city, res):
                h = {"state": "never", "code": "price", "price_city": round(buy_city, 2)}
            else:
                if first is None:
                    first = await _is_first_sale(db, seller)
                wait = float(cfg["newbie_delay_min"] if first else cfg["auto_price_delay_min"]) - age
                h = {"state": "wait", "eta_min": int(wait + 0.999), "eta_sec": int(wait * 60 + 0.999)} if wait > 0 else {"state": "soon"}
        else:
            buy_city, _ = prices_city(cfg, res)
            if not cfg["real_buy_enabled"] or float(cfg["daily_budget_ton"]) <= 0:
                h = {"state": "never", "code": "real_off"}
            elif not at_or_below_city_price(price, buy_city, res):
                h = {"state": "never", "code": "price", "price_city": round(buy_city, 2)}
            else:
                wait = float(cfg["min_lot_age_min"]) - age
                h = {"state": "wait", "eta_min": int(wait + 0.999), "eta_sec": int(wait * 60 + 0.999)} if wait > 0 else {"state": "soon"}
        if h["state"] in ("soon", "wait"):
            room = await stock_cap(db, cfg, res, targets) - int((inv.get(res) or {}).get("amount", 0) or 0)
            units_left = int(cfg["player_daily_cap_units"]) - int(g.get("units", 0) or 0)
            if target == "real":
                money_left = min(float(cfg["daily_budget_ton"]) - float(daily.get("real_spent_ton", 0) or 0),
                                 float(cfg["player_daily_cap_ton"]) - (float(g.get("ton", 0) or 0) - float(g.get("bonus_ton", 0) or 0)))
            else:
                money_left = min(float(cfg["bonus_daily_cap_city"]) / 1000.0 - float(daily.get("bonus_spent_ton", 0) or 0),
                                 float(cfg["per_newbie_daily_cap_city"]) / 1000.0 - float(g.get("bonus_ton", 0) or 0))
            step = 1
            if room < step:
                h = {"state": "later", "code": "stock"}
            elif units_left < step or price <= 0 or money_left + 1e-9 < price * step:
                h = {"state": "later", "code": "limit"}
        out[lst.get("id")] = h
    return out


# ───────────────────────────── buy side ─────────────────────────────
BUY_ORDER = [("resource_type", 1), ("price_per_unit", 1), ("created_at", 1), ("id", 1)]


async def buy_candidates(db, query):
    """Stream best asks per resource. Always recheck eligibility and limits at settlement."""
    cfg = await get_config(db)
    if not cfg["newbie_buy_enabled"] and not cfg["real_buy_enabled"]:
        return
    resources = sorted(cfg["buy_resources"])
    fields = {"resource_type": 1, "id": 1, "price_per_unit": 1}
    ceilings = {key: prices_city(cfg, key)[0] for key in resources}
    cursor = db.market_listings.find({**query, "resource_type": {"$in": resources}}, fields).sort(BUY_ORDER)
    async for lot in cursor:
        res = lot["resource_type"]
        price = float(lot.get("price_per_unit") or 0)
        if price > 0 and at_or_below_city_price(price, ceilings[res], res):
            yield lot


async def run_buy_side(db, apply_sale, dry=False, only_listing=None, newbie_delay_min=None, instant=False):
    from core import atomic
    if dry or atomic.active():
        return await _buy_pass(db, apply_sale, dry, only_listing, newbie_delay_min, instant)
    # Re-read limits and stock in each transaction. Concurrent purchases contend on the day's row.
    await db.mm_daily.create_index("day", unique=True)
    await db.mm_inventory.create_index("resource", unique=True)
    await db.mm_trades.create_index([("side", 1), ("resource", 1), ("ts", -1)])
    query = {"status": "active", "is_bot": {"$ne": True}, "tutorial": {"$ne": True},
             "seller_id": {"$nin": ["BOT_ADMIN", CITY_MARKET_ID]}}
    if only_listing:
        query["id"] = only_listing
    totals = {"bought": 0, "newbie": 0, "spent_real_ton": 0.0, "spent_bonus_ton": 0.0,
              "auto_price": 0, "skipped": {}, "decisions": []}
    cfg = await get_config(db)
    if not cfg["newbie_buy_enabled"] and not cfg["real_buy_enabled"]:
        totals["skipped"]["disabled"] = 1
        return totals
    targets = await stock_targets(db, cfg)          # once per cycle, not per lot
    async for lot in buy_candidates(db, query):
        if not lot.get("id"):
            continue
        try:
            result = await atomic.run(db, lambda store: _buy_pass(
                store, apply_sale, False, lot["id"], newbie_delay_min, instant, targets))
        except HTTPException as error:
            reason = str(error.detail)
            totals["skipped"][reason] = totals["skipped"].get(reason, 0) + 1
            continue
        for key in ("bought", "newbie", "spent_real_ton", "spent_bonus_ton", "auto_price"):
            totals[key] += result.get(key, 0)
        for key, n in result["skipped"].items():
            totals["skipped"][key] = totals["skipped"].get(key, 0) + n
    return totals


async def _buy_pass(db, apply_sale: Optional[ApplySale], dry: bool = False, only_listing: Optional[str] = None,
                       newbie_delay_min: Optional[float] = None, instant: bool = False,
                       targets: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """One buy pass. `dry=True` buys nothing: it returns, for every active player lot, what the City Market would do
    with it and why (admin «Почему лот не выкупается»).
    `only_listing` + `newbie_delay_min`: the guide (step 34) asks for ONE lot — the newcomer's first sale — 10 s after
    it went up instead of waiting for the 5-minute cycle; every other rule (price, caps, budget) stays the same.
    `instant` (with `only_listing`): «Торговля» — the player sold into the City's buy order in the book: no waiting,
    every other rule the same."""
    from core import atomic
    cfg = await get_config(db)
    if newbie_delay_min is not None:
        cfg = {**cfg, "newbie_delay_min": float(newbie_delay_min)}
    out = {"bought": 0, "newbie": 0, "skipped": {}, "spent_real_ton": 0.0, "spent_bonus_ton": 0.0}
    decisions: List[Dict[str, Any]] = []
    out["decisions"] = decisions
    cur: Dict[str, Any] = {}
    if not cfg["newbie_buy_enabled"] and not cfg["real_buy_enabled"]:
        out["skipped"]["disabled"] = 1
        if not dry:
            return out

    def skip(reason: str, detail: str = ""):
        out["skipped"][reason] = out["skipped"].get(reason, 0) + 1
        if dry and cur:
            decisions.append({**cur, "decision": "skip", "reason": reason, "detail": detail})

    daily = await _daily(db)
    real_left = max(0.0, float(cfg["daily_budget_ton"]) - float(daily.get("real_spent_ton", 0)))
    bonus_left = max(0.0, float(cfg["bonus_daily_cap_city"]) / 1000.0 - float(daily.get("bonus_spent_ton", 0)))
    groups: Dict[str, Dict[str, float]] = {g: dict(v) for g, v in (daily.get("groups") or {}).items()}
    day_total = float(daily.get("bought_ton", 0) or 0)
    res_units: Dict[str, int] = {k: int(v or 0) for k, v in (daily.get("res_units") or {}).items()}
    inv = await stock(db)
    if targets is None:
        targets = await stock_targets(db, cfg)
    gcache: Dict[str, str] = {}
    now = _now()

    q = {"status": "active", "is_bot": {"$ne": True}, "tutorial": {"$ne": True},
         "seller_id": {"$nin": ["BOT_ADMIN", CITY_MARKET_ID]}, "resource_type": {"$in": list(cfg["buy_resources"])}}
    if only_listing:
        q["id"] = only_listing
    from core.pricing import level0_price_ton
    sys_price_cache: Dict[str, float] = {}
    # one cycle may see many lots of the same seller: look each seller up once
    seller_cache: Dict[str, Any] = {}
    target_cache: Dict[str, str] = {}
    first_sale_cache: Dict[str, bool] = {}
    async def _first_sale(seller):
        if seller["id"] not in first_sale_cache:
            first_sale_cache[seller["id"]] = await _is_first_sale(db, seller)
        return first_sale_cache[seller["id"]]

    if dry:
        # lots of resources the City Market does not buy at all
        async for lst in db.market_listings.find(
                {**{k: v for k, v in q.items() if k != "resource_type"},
                 "resource_type": {"$nin": list(cfg["buy_resources"])}}, {"_id": 0}).limit(200):
            decisions.append({"listing_id": lst.get("id"), "resource": lst.get("resource_type"), "amount": lst.get("amount"),
                              "price_city": round(float(lst.get("price_per_unit") or 0) * 1000, 4),
                              "seller": lst.get("seller_username") or lst.get("seller_id"), "decision": "skip",
                              "reason": "resource_not_bought",
                              "detail": "Город не покупает этот ресурс (его нет в списке «Выкупать»)."})

    async for lst in db.market_listings.find(q, {"_id": 0}).sort(BUY_ORDER).limit(1000 if dry else 0):
        res = lst["resource_type"]
        cur = {"listing_id": lst.get("id"), "resource": res, "amount": lst.get("amount"),
               "price_city": round(float(lst.get("price_per_unit") or 0) * 1000, 4),
               "seller": lst.get("seller_username") or lst.get("seller_id"), "created_at": lst.get("created_at")}
        price = float(lst.get("price_per_unit") or 0)
        base = _base_ton(res)
        created = _parse(lst.get("created_at"))
        if price <= 0 or base <= 0 or not created:
            skip("bad_lot")
            continue
        age_min = (now - created).total_seconds() / 60.0
        _sk = lst.get("seller_id") or lst.get("seller_email") or ""
        if _sk not in seller_cache:
            seller_cache[_sk] = await _seller_user(db, lst)
        seller = seller_cache[_sk]
        if not seller or not seller.get("id"):
            skip("no_seller")
            continue

        if res not in sys_price_cache:
            sys_price_cache[res] = await level0_price_ton(db, res)
        sys_price = sys_price_cache[res]
        if seller["id"] not in target_cache:
            target_cache[seller["id"]] = await payout_target(db, seller)
        target = target_cache[seller["id"]]
        source = await db.users.find_one({"id": seller["id"]}, {"bonus_buyback": 1})
        if ((source or {}).get("bonus_buyback") or {}).get(res, 0) > 0:
            target = "bonus"               # real = owns a level 1+ business

        # level-0 sellers (bonus payout) — «Выкуп у новичков»
        newbie_ok = bool(cfg["newbie_buy_enabled"]) and target == "bonus"
        # 1) first sale ever, at most the system price (what level-0 lots use)
        # every seller writes his own price; the City buys at or below its buy price («Цена выкупа» in the admin)
        buy_city, _sell_city = prices_city(cfg, res)
        cheap = at_or_below_city_price(price, buy_city, res)
        # 1) a level-0 seller's first sale ever: bought quickly
        instant = instant or not cfg.get("player_limits_enabled")
        newbie = newbie_ok and (instant or age_min >= cfg["newbie_delay_min"]) and cheap and await _first_sale(seller)
        # 2) later lots of a level-0 seller
        auto = newbie_ok and (instant or age_min >= cfg["auto_price_delay_min"]) and cheap
        # 3) level 1+ sellers — «Выкуп за реальные деньги»
        aged = bool(cfg["real_buy_enabled"]) and target == "real" and (instant or age_min >= cfg["min_lot_age_min"]) \
            and at_or_below_city_price(price, buy_city, res)
        if dry:
            cur.update({"seller_kind": "новичок (выплата бонусом)" if target == "bonus" else "игрок 1+ (выплата реальными)",
                        "age_min": round(age_min, 1), "system_price_city": round(sys_price * 1000, 4),
                        "city_buy_price_city": round(buy_city, 4)})
        if not (newbie or auto or aged):
            if target == "bonus":
                if not cfg["newbie_buy_enabled"]:
                    why = "«Выкуп у новичков» выключен."
                elif not cheap:
                    why = (f"Цена лота {price * 1000:g} $CITY выше цены выкупа города {buy_city:g} $CITY за ед.")
                else:
                    why = f"Лоту {age_min:.0f} мин — выкуп через {cfg['auto_price_delay_min']} мин после выставления."
            else:
                if not cfg["real_buy_enabled"]:
                    why = ("У продавца есть бизнес 1+ уровня, а «Выкуп за реальные деньги» выключен — "
                           "такие лоты город не покупает.")
                elif not at_or_below_city_price(price, buy_city, res):
                    why = (f"У продавца есть бизнес 1+ уровня: город покупает такие лоты только по цене не выше "
                           f"{buy_city:g} $CITY за ед. (базовая цена − {cfg['buy_discount_pct']}%), а лот стоит "
                           f"{price * 1000:g} $CITY.")
                else:
                    why = f"Лоту {age_min:.0f} мин — сначала {cfg['min_lot_age_min']} мин ждём живого покупателя."
            skip("price_or_age", why)
            continue
        reason = "aged_lot" if aged else ("auto_price" if auto and (instant or not newbie) else "newbie")

        units = int(lst.get("amount") or 0)
        if reason == "newbie":
            units = min(units, int(cfg["newbie_max_units"]))
        cap_units = await stock_cap(db, cfg, res, targets)
        room = cap_units - int((inv.get(res) or {}).get("amount", 0) or 0)
        remaining_value = float(cfg["inventory_cap_ton"]) - float((inv.get(res) or {}).get("cost_ton", 0))
        units = min(units, room, int((remaining_value + 1e-9) / price))
        if units <= 0:
            skip("stock_full", f"Запас города по этому ресурсу полон ({cap_units} ед. — цель запаса по спросу, "
                               f"продавцам и бюджету).")
            continue
        res_lim = (cfg.get(DAILY_UNITS_KEY) or {}).get(res)
        if res_lim is not None:
            units = min(units, int(res_lim) - int(res_units.get(res, 0)))
            if units <= 0:
                skip("daily_units", f"Объём выкупа этого ресурса на сегодня исчерпан ({res_lim} ед. в сутки).")
                continue

        gid = await device_group(db, seller["id"], gcache)
        g = groups.get(gid, {"ton": 0.0, "units": 0})
        units = min(units, int(cfg["player_daily_cap_units"]) - int(g.get("units", 0)))
        # the TON cap protects the real-money budget: level 1+ sellers only (newbies are paid bonus and have their own
        # per-newbie / all-newbies bonus caps below)
        if target == "real":
            units = min(units, int((float(cfg["player_daily_cap_ton"]) - (float(g.get("ton", 0) or 0) - float(g.get("bonus_ton", 0) or 0)) + 1e-9) // price))
        left = (real_left if target == "real" else bonus_left)
        if target == "bonus":
            newbie_left = float(cfg["per_newbie_daily_cap_city"]) / 1000.0 - float(g.get("bonus_ton", 0) or 0)
            left = min(left, max(0.0, newbie_left))
        if left != float("inf"):
            units = min(units, int((left + 1e-9) // price))   # tolerance: 0.03 / 0.003 must give 10, not 9
        # every tier is bought per unit: a cap may leave part of the lot on sale — players can buy any number of units
        if units <= 0:
            skip("budget" if left < price else "player_cap",
                 ("Исчерпан дневной бюджет / лимит бонусных выплат." if left < price
                  else (f"Исчерпан дневной лимит на игрока: сегодня город уже купил у него (и у аккаунтов с его "
                        f"устройства) {float(g.get('ton', 0)):.3f} GRAM / {int(g.get('units', 0))} ед. при лимите "
                        + (f"{cfg['player_daily_cap_ton']} GRAM / " if target == "real" else "")
                        + f"{cfg['player_daily_cap_units']} ед.")))
            if target == "real" and real_left < price and not dry:
                await _inc_daily(db, {}, {"budget_exhausted": True})
            continue

        cost = round(units * price, 6)
        share_vol = day_total + cost
        if share_vol >= cfg["share_min_volume_ton"] and \
                (float(g.get("ton", 0)) + cost) / share_vol * 100.0 > cfg["max_player_share_pct"] and reason != "newbie" \
                and (target == "real" or cfg.get("share_rule_newbies")):
            skip("player_share", (f"Доля игрока в выкупе дня стала бы "
                                  f"{(float(g.get('ton', 0)) + cost) / share_vol * 100:.0f}% (лимит "
                                  f"{cfg['max_player_share_pct']}%): лот на {cost:.3f} GRAM, всего выкуплено за день "
                                  f"{day_total:.3f} GRAM. Правило действует, когда выкуп дня ≥ "
                                  f"{cfg['share_min_volume_ton']} GRAM."))
            if not dry:
                await _inc_daily(db, {"skipped_share": 1})
            continue
        if dry:
            decisions.append({**cur, "decision": "buy", "units": units, "cost_city": round(cost * 1000, 4),
                              "reason": reason, "detail": f"Будет выкуплено {units} ед. в ближайший цикл (раз в 5 мин)."})
            continue

        # Reserve atomically so a player buying the same lot at the same time
        # can never get units the City Market already took.
        from pymongo import ReturnDocument
        before = await db.market_listings.find_one_and_update(
            {"id": lst["id"], "status": "active", "amount": {"$gte": units}},
            {"$inc": {"amount": -units}}, return_document=ReturnDocument.BEFORE)
        if not before:
            skip("race")
            continue
        remaining = int(before["amount"]) - units
        set_ = {"total_price": round(remaining * price, 6)} if remaining > 0 else \
            {"status": "sold", "sold_at": now.isoformat(), "sold_via": "city_market"}
        await db.market_listings.update_one({"id": lst["id"]}, {"$set": set_})

        try:
            res_sale = await apply_sale(before, units, CITY_MARKET_NAME, "city_market",
                                        payout=target, skip_listing_update=True, city_market=True)
        except Exception as e:
            if atomic.active():
                raise
            # give the units back to the player's lot if the seller-side failed
            await db.market_listings.update_one({"id": lst["id"]},
                                                {"$inc": {"amount": units}, "$set": {"status": "active"}})
            logger.error(f"city market: sale failed for lot {lst['id']}: {e}")
            skip("error")
            continue

        await _stock_add(db, res, units, cost)
        inv.setdefault(res, {"amount": 0})["amount"] = int((inv.get(res) or {}).get("amount", 0) or 0) + units
        trade = {"id": str(uuid.uuid4()), "side": "buy", "resource": res, "units": units,
                 "price_ton": price, "total_ton": cost, "user_id": seller["id"], "group": gid,
                 "listing_id": lst["id"], "payout": target,
                 "seller_received_ton": float((res_sale or {}).get("seller_received_ton", 0) or 0),
                 "reason": reason,
                 "lot_age_min": round(age_min, 1), "ts": now.isoformat(), "day": _day(now)}
        await db.mm_trades.insert_one(dict(trade))
        spend_key = "real_spent_ton" if target == "real" else "bonus_spent_ton"
        res_units[res] = res_units.get(res, 0) + units
        await _inc_daily(db, {spend_key: cost, "bought_ton": cost, "bought_units": units, f"res_units.{res}": units,
                              f"groups.{gid}.ton": cost, f"groups.{gid}.units": units,
                              **({f"groups.{gid}.bonus_ton": cost} if target == "bonus" else {})})
        if target == "real":
            real_left -= cost
            out["spent_real_ton"] += cost
        else:
            bonus_left -= cost
            out["spent_bonus_ton"] += cost
        groups[gid] = {"ton": float(g.get("ton", 0)) + cost, "units": int(g.get("units", 0)) + units,
                       "bonus_ton": float(g.get("bonus_ton", 0) or 0) + (cost if target == "bonus" else 0.0)}
        day_total += cost
        out["bought"] += 1
        out["newbie"] += 1 if reason == "newbie" else 0
        first_sale_cache[seller["id"]] = False
        out["auto_price"] = out.get("auto_price", 0) + (1 if reason == "auto_price" else 0)
        # the seller's quests and league count this sale inside apply_sale (server._admin_buyout_apply_sale)
    return out


# ───────────────────────────── sell side ─────────────────────────────
async def run_sell_side(db) -> Dict[str, Any]:
    cfg = await get_config(db)
    out = {"created": 0, "updated": 0, "cancelled": 0}
    inv = await stock(db)
    active = {l["resource_type"]: l async for l in db.market_listings.find(
        {"seller_id": CITY_MARKET_ID, "status": "active"}, {"_id": 0})}
    for res in set(cfg["sell_resources"]) | set(active):
        have = int((inv.get(res) or {}).get("amount", 0) or 0)
        # everything the city bought goes up for sale
        want = have if (cfg["sell_enabled"] and res in cfg["sell_resources"]) else 0
        price = round(prices_city(cfg, res)[1] / 1000.0, 6)
        lst = active.get(res)
        if want <= 0:
            if lst:
                await db.market_listings.update_one({"id": lst["id"]}, {"$set": {"status": "cancelled"}})
                out["cancelled"] += 1
            continue
        if lst:
            if int(lst.get("amount") or 0) != want or abs(float(lst.get("price_per_unit") or 0) - price) > 1e-12:
                await db.market_listings.update_one({"id": lst["id"]}, {"$set": {
                    "amount": want, "price_per_unit": price, "total_price": round(want * price, 6)}})
                out["updated"] += 1
            continue
        await db.market_listings.insert_one({
            "id": str(uuid.uuid4()), "resource_type": res, "amount": want, "price_per_unit": price,
            "total_price": round(want * price, 6), "seller_id": CITY_MARKET_ID,
            "seller_username": CITY_MARKET_NAME, "seller_email": None,
            "is_bot": True, "is_city_market": True, "status": "active", "created_at": _now().isoformat(),
        })
        out["created"] += 1
    return out


async def on_player_bought(db, listing: Dict[str, Any], units: int, total_cost: float, buyer_id: Optional[str]) -> None:
    """Hook from /market/buy: a player bought from the City Market."""
    if listing.get("seller_id") != CITY_MARKET_ID:
        return
    res = listing.get("resource_type")
    await _stock_remove(db, res, int(units))
    now = _now()
    await db.mm_trades.insert_one({"id": str(uuid.uuid4()), "side": "sell", "resource": res, "units": int(units),
                                   "price_ton": float(listing.get("price_per_unit") or 0),
                                   "total_ton": round(float(total_cost), 6), "user_id": buyer_id,
                                   "listing_id": listing.get("id"), "ts": now.isoformat(), "day": _day(now)})
    await _inc_daily(db, {"sold_ton": round(float(total_cost), 6), "sold_units": int(units)})


async def run_cycle(db, apply_sale: ApplySale) -> Dict[str, Any]:
    buy = await run_buy_side(db, apply_sale)
    sell = await run_sell_side(db)
    if buy.get("bought") or sell.get("created") or sell.get("cancelled"):
        logger.info(f"🏙 City Market cycle: buy={buy} sell={sell}")
    return {"buy": buy, "sell": sell}


# ───────────────────────────── analytics ─────────────────────────────
def _median_min(pairs: List[tuple]) -> Optional[float]:
    vals = [(b - a).total_seconds() / 60.0 for a, b in pairs if a and b and b >= a]
    return round(statistics.median(vals), 1) if vals else None


async def _time_to_sell(db, start: datetime, end: datetime) -> Dict[str, Any]:
    q = {"status": "sold", "is_bot": {"$ne": True}, "tutorial": {"$ne": True},
         "sold_at": {"$gte": start.isoformat(), "$lt": end.isoformat()}}
    to_players, to_city = [], []
    async for l in db.market_listings.find(q, {"_id": 0, "created_at": 1, "sold_at": 1, "sold_via": 1}):
        pair = (_parse(l.get("created_at")), _parse(l.get("sold_at")))
        (to_city if l.get("sold_via") == "city_market" else to_players).append(pair)
    allp = to_players + to_city
    return {"lots_sold": len(allp), "sold_to_players": len(to_players), "sold_to_city": len(to_city),
            "city_share_pct": round(100.0 * len(to_city) / len(allp), 1) if allp else None,
            "median_minutes": _median_min(allp), "median_minutes_players_only": _median_min(to_players)}


async def analytics(db, days: int = 7) -> Dict[str, Any]:
    from business_config import RESOURCE_TYPES
    cfg = await get_config(db)
    now = _now()
    start = now - timedelta(days=days)
    prev_start = start - timedelta(days=days)
    trades = await db.mm_trades.find({"ts": {"$gte": start.isoformat()}}, {"_id": 0}).to_list(100000)
    buys = [t for t in trades if t["side"] == "buy"]
    sells = [t for t in trades if t["side"] == "sell"]
    s = lambda rows, k: round(sum(float(r.get(k, 0) or 0) for r in rows), 6)  # noqa: E731

    inv = await stock(db)
    per_res: Dict[str, Dict[str, Any]] = {}
    for t in trades:
        r = per_res.setdefault(t["resource"], {"bought_units": 0, "bought_ton": 0.0, "sold_units": 0, "sold_ton": 0.0})
        side = "bought" if t["side"] == "buy" else "sold"
        r[f"{side}_units"] += int(t.get("units", 0))
        r[f"{side}_ton"] = round(r[f"{side}_ton"] + float(t.get("total_ton", 0)), 6)
    resources = []
    targets = await stock_targets(db, await get_config(db))
    for res in sorted(set(per_res) | set(inv)):
        p = per_res.get(res, {"bought_units": 0, "bought_ton": 0.0, "sold_units": 0, "sold_ton": 0.0})
        have = int((inv.get(res) or {}).get("amount", 0) or 0)
        daily_sold = p["sold_units"] / max(1, days)
        resources.append({
            "resource": res, "name": (RESOURCE_TYPES.get(res) or {}).get("name_ru") or res, **p,
            "avg_buy_price_ton": round(p["bought_ton"] / p["bought_units"], 6) if p["bought_units"] else None,
            "avg_sell_price_ton": round(p["sold_ton"] / p["sold_units"], 6) if p["sold_units"] else None,
            "stock_units": have, "stock_value_ton": round(have * _base_ton(res), 6),
            "days_of_cover": round(have / daily_sold, 1) if daily_sold > 0 else None,
            "stock_target": targets.get(res),
        })

    series = []
    for i in range(days - 1, -1, -1):
        d = _day(now - timedelta(days=i))
        dd = [t for t in trades if t.get("day") == d]
        series.append({"date": d,
                       "bought_ton": s([t for t in dd if t["side"] == "buy"], "total_ton"),
                       "sold_ton": s([t for t in dd if t["side"] == "sell"], "total_ton")})

    total_buy = s(buys, "total_ton")
    by_group: Dict[str, Dict[str, Any]] = {}
    for t in buys:
        g = by_group.setdefault(t.get("group") or t["user_id"], {"ton": 0.0, "units": 0, "users": set()})
        g["ton"] += float(t["total_ton"])
        g["units"] += int(t["units"])
        g["users"].add(t["user_id"])
    top = []
    for gid, g in sorted(by_group.items(), key=lambda kv: -kv[1]["ton"])[:10]:
        u = await db.users.find_one({"id": gid}, {"_id": 0, "username": 1, "email": 1}) or {}
        share = round(100.0 * g["ton"] / total_buy, 1) if total_buy else 0.0
        # same threshold as the buy side: the share rule only means something
        # once the day/period has real volume
        over_share = total_buy >= float(cfg["share_min_volume_ton"]) and share > cfg["max_player_share_pct"]
        top.append({"group": gid, "username": u.get("username") or u.get("email") or gid,
                    "accounts": len(g["users"]), "ton": round(g["ton"], 6), "units": g["units"],
                    "share_pct": share, "over_share": over_share,
                    "flag": over_share or len(g["users"]) > 1})

    today = await _daily(db)
    stock_value = round(sum(r["stock_value_ton"] for r in resources), 6)
    alerts = []
    if not cfg["newbie_buy_enabled"]:
        alerts.append({"level": "info", "code": "newbie_off", "text": "Выкуп у новичков выключен."})
    if not cfg["real_buy_enabled"]:
        alerts.append({"level": "info", "code": "real_off", "text": "Выкуп за реальные деньги выключен."})
    elif float(cfg["daily_budget_ton"]) <= 0:
        alerts.append({"level": "warning", "code": "no_budget",
                       "text": "Выкуп за реальные деньги включён, но дневной бюджет 0 — он ничего не купит."})
    if today.get("budget_exhausted"):
        alerts.append({"level": "warning", "code": "budget_exhausted", "text": "Дневной бюджет на сегодня исчерпан."})
    for t in top:
        if t["over_share"]:
            alerts.append({"level": "warning", "code": "player_share",
                           "text": f"Игрок {t['username']}: {t['share_pct']}% всех покупок рынка."})
    return {
        "period_days": days, "config": cfg,
        "totals": {
            "bought_units": sum(int(t["units"]) for t in buys), "bought_ton": total_buy,
            "bought_real_ton": s([t for t in buys if t.get("payout") == "real"], "total_ton"),
            "bought_bonus_ton": s([t for t in buys if t.get("payout") == "bonus"], "total_ton"),
            "sold_units": sum(int(t["units"]) for t in sells), "sold_ton": s(sells, "total_ton"),
            "net_cash_ton": round(s(sells, "total_ton") - total_buy, 6),
            "stock_value_ton": stock_value,
            "result_incl_stock_ton": round(s(sells, "total_ton") - total_buy + stock_value, 6),
            "unique_sellers": len({t["user_id"] for t in buys}),
            "unique_buyers": len({t["user_id"] for t in sells if t.get("user_id")}),
            "newbie_sales": sum(1 for t in buys if t.get("reason") == "newbie"),
            "auto_price_sales": sum(1 for t in buys if t.get("reason") == "auto_price"),
            "aged_lot_sales": sum(1 for t in buys if t.get("reason") == "aged_lot"),
            "newbies_helped": len({t["user_id"] for t in buys if t.get("reason") == "newbie"}),
        },
        "today": {
            "budget_ton": float(cfg["daily_budget_ton"]), "real_spent_ton": round(float(today.get("real_spent_ton", 0)), 6),
            "bonus_cap_ton": float(cfg["bonus_daily_cap_city"]) / 1000.0,
            "bonus_spent_ton": round(float(today.get("bonus_spent_ton", 0)), 6),
            "skipped_share": int(today.get("skipped_share", 0) or 0),
            "bought_ton": round(float(today.get("bought_ton", 0) or 0), 6),
            "bought_units": int(today.get("bought_units", 0) or 0),
            "sold_ton": round(float(today.get("sold_ton", 0) or 0), 6),
            "sold_units": int(today.get("sold_units", 0) or 0),
        },
        "liquidity": {"current": await _time_to_sell(db, start, now),
                      "previous": await _time_to_sell(db, prev_start, start)},
        "resources": resources, "series": series, "top_sellers": top, "alerts": alerts,
    }


# ───────────────────────────── API ─────────────────────────────
def create_market_maker_router(db, get_current_admin, apply_sale: ApplySale) -> APIRouter:
    router = APIRouter(prefix="/api/admin/market-maker", tags=["market-maker"])

    @router.get("/config")
    async def r_get_config(_=Depends(get_current_admin)):
        return await get_config(db)

    @router.put("/config")
    async def r_put_config(patch: Dict[str, Any], _=Depends(get_current_admin)):
        cfg = await save_config(db, patch)
        await run_sell_side(db)              # apply on/off and prices to the lots right away
        try:                                 # a raised buy price: lots now at or below it are bought at once
            await run_buy_side(db, apply_sale)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"city market: buy after the config change failed: {e}")
        return cfg

    @router.get("/catalog")
    async def r_catalog(_=Depends(get_current_admin)):
        """All resource types with tier, table price and the level-0 system price."""
        from business_config import RESOURCE_TYPES
        from core.pricing import level0_price_ton
        cfg = await get_config(db)
        rows = []
        for rid, m in RESOURCE_TYPES.items():
            rows.append({
                "id": rid, "name": m.get("name_ru") or m.get("name_en") or rid, "icon": m.get("icon", ""),
                "tier": int(m.get("tier", 1) or 1),
                "base_price_city": float(m.get("base_price", 0) or 0),
                "system_price_city": round(await level0_price_ton(db, rid) * 1000, 4),
                "buy": rid in cfg["buy_resources"], "sell": rid in cfg["sell_resources"],
                "auto_buy_city": round(base_city(rid) * (100 - float(cfg["buy_discount_pct"])) / 100.0, 4),
                "auto_sell_city": round(base_city(rid) * (100 + float(cfg["sell_markup_pct"])) / 100.0, 4),
                "buy_city": prices_city(cfg, rid)[0], "sell_city": prices_city(cfg, rid)[1],
                "override": (cfg.get(OVERRIDES_KEY) or {}).get(rid) or {},
            })
        rows.sort(key=lambda r: (r["tier"], r["name"]))
        return {"resources": rows}

    @router.get("/analytics")
    async def r_analytics(days: int = 7, _=Depends(get_current_admin)):
        if days < 1 or days > 90:
            raise HTTPException(status_code=400, detail="days must be 1..90")
        return await analytics(db, days)

    @router.get("/trades")
    async def r_trades(limit: int = 50, side: Optional[str] = None, _=Depends(get_current_admin)):
        q = {"side": side} if side in ("buy", "sell") else {}
        rows = await db.mm_trades.find(q, {"_id": 0}).sort("ts", -1).limit(max(1, min(limit, 500))).to_list(500)
        return {"trades": rows}

    @router.get("/lots-check")
    async def r_lots_check(_=Depends(get_current_admin)):
        """Every active player lot and what the City Market does with it — and why (nothing is bought)."""
        r = await run_buy_side(db, None, dry=True)
        return {"lots": r["decisions"]}

    @router.post("/run")
    async def r_run(_=Depends(get_current_admin)):
        return await run_cycle(db, apply_sale)

    @router.post("/stock/writeoff")
    async def r_stock_writeoff(body: Dict[str, Any], admin=Depends(get_current_admin)):
        """Reduce the city's stock of a resource: {resource, units, reason?}."""
        name = getattr(admin, "username", None) or getattr(admin, "email", None) or getattr(admin, "id", "") or ""
        return await stock_writeoff(db, str(body.get("resource") or ""), body.get("units"), str(name),
                                    str(body.get("reason") or ""))

    @router.get("/stock/writeoffs")
    async def r_stock_writeoffs(limit: int = 20, _=Depends(get_current_admin)):
        rows = await db.mm_writeoffs.find({}, {"_id": 0}).sort("ts", -1).limit(max(1, min(limit, 200))).to_list(200)
        return {"writeoffs": rows}

    return router


def create_city_prices_router(db) -> APIRouter:
    """Public: the City Market («государство») prices of every resource — what it pays (buy) and asks (sell)."""
    router = APIRouter(prefix="/api/city-market", tags=["city-market"])

    @router.get("/prices")
    async def r_prices():
        from business_config import RESOURCE_TYPES
        cfg = await get_config(db)
        out = {}
        for rid in RESOURCE_TYPES:
            if rid.endswith("_tutorial"):
                continue
            buy, sell = prices_city(cfg, rid)
            out[rid] = {"buy_city": buy, "sell_city": sell, "buys": rid in cfg["buy_resources"],
                        "base_city": base_city(rid)}
        return {"prices": out}

    return router
