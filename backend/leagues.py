"""GRAM City — weekly leagues (shown on the «Общение» page).

Competition by ACTIVITY and TRADE, not by wealth, inside small groups of equals
so a newcomer can actually win.

Structure
    5 divisions: Бронза → Серебро → Золото → Платина → Алмаз (0..4).
    Week = Monday 00:00 – Sunday 23:59 (Moscow time).
    Groups of `group_size` players of one division, rebuilt every week. Accounts
    sharing a device are never put in the same group.

Three ratings in every group (each can be switched off by the admin)
    points     — activity points (daily/weekly goals, shifts, repairs, sales,
                 streak days) with per-action and per-day caps;
    units_sold — units of resources sold this week — to other players and to the City (owner, 5 Dec 2026);
    ton_sold   — TON the seller earned from those sales this week (after the sale tax).
    Sale points come from the day's sales together. Sales between linked accounts (one device:
    quests.accounts_linked) never count.
    The live hook moves the board at once; `recount_sales` rebuilds units_sold / ton_sold of the week for every
    player from the sales ledger (every 30 min and before the prizes), so no sale is lost or miscounted.

End of week
    Rewards per rating and place (bonus $CITY, non-withdrawable), streak shields
    for the top N of the points rating, promotion / relegation by the rating the
    admin picks (default: points). Results are notified to every member.

Everything in DEFAULT_CONFIG is editable in the admin (Лиги tab).
"""
from __future__ import annotations

import logging
import math
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

from core.bg import spawn_bg
from core.dtutils import to_aware
from core.timeutil import MSK

logger = logging.getLogger(__name__)

DIVISIONS = ["bronze", "silver", "gold", "platinum", "diamond"]
DIVISION_NAMES_RU = ["Бронза", "Серебро", "Золото", "Платина", "Алмаз"]
BOARDS = ["points", "units_sold", "ton_sold"]

DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "group_size": 30,
    "promote_count": 5,
    "relegate_count": 5,
    "promotion_board": "points",
    "daily_points_cap": 150,
    "points": {                      # points per action
        "daily_goal": 10, "weekly_goal": 30, "shift_start": 2, "repair": 3,
        "sale_per_0_01_ton": 1, "streak_day": 5,
    },
    "caps": {                        # max actions counted per day (sale: max points per day)
        "daily_goal": 3, "weekly_goal": 3, "shift_start": 6, "repair": 3, "sale": 50, "streak_day": 1,
    },
    "boards": {
        "points":     {"enabled": True, "rewards_city": [300, 150, 150]},
        "units_sold": {"enabled": True, "rewards_city": [200, 100, 100]},
        "ton_sold":   {"enabled": True, "rewards_city": [200, 100, 100]},
    },
    "shield_top_n": 10,              # streak shield for the top N of the points rating
}

_DB = None


def init(db) -> None:
    global _DB
    _DB = db


def _now() -> datetime:
    return datetime.now(timezone.utc)


def week_key(dt: Optional[datetime] = None) -> str:
    d = (dt or _now()).astimezone(MSK)
    iso = d.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def week_bounds(key: str) -> tuple:
    year, w = key.split("-W")
    monday = datetime.fromisocalendar(int(year), int(w), 1).replace(tzinfo=MSK)
    return monday.astimezone(timezone.utc), (monday + timedelta(days=7)).astimezone(timezone.utc)


def _day() -> str:
    return _now().astimezone(MSK).date().isoformat()


# ───────────────────────────── config ─────────────────────────────
def _merge(base: Dict, over: Dict) -> Dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v)
        else:
            out[k] = v
    return out


async def get_config(db=None) -> Dict[str, Any]:
    db = db if db is not None else _DB

    async def load():
        doc = await db.admin_settings.find_one({"type": "leagues"}, {"_id": 0}) or {}
        doc.pop("type", None)
        return _merge(DEFAULT_CONFIG, doc)
    from core.ttl_cache import cached
    import copy
    return copy.deepcopy(await cached(f"cfg:leagues:{id(db)}", 30, load, owner=db))


async def save_config(db, patch: Dict[str, Any]) -> Dict[str, Any]:
    cur = await get_config(db)
    new = _merge(cur, patch or {})
    # validation
    for k in ("group_size", "promote_count", "relegate_count", "daily_points_cap", "shield_top_n"):
        try:
            new[k] = int(new[k])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{k} must be an integer")
        if new[k] < 0:
            raise HTTPException(status_code=400, detail=f"{k} must be >= 0")
    if new["group_size"] < 2:
        raise HTTPException(status_code=400, detail="group_size must be >= 2")
    if new["promote_count"] + new["relegate_count"] > new["group_size"]:
        raise HTTPException(status_code=400, detail="promote_count + relegate_count must not exceed group_size")
    if new["promotion_board"] not in BOARDS:
        raise HTTPException(status_code=400, detail=f"promotion_board must be one of {BOARDS}")
    for sect in ("points", "caps"):
        for k, v in list(new[sect].items()):
            if k not in DEFAULT_CONFIG[sect]:
                raise HTTPException(status_code=400, detail=f"unknown {sect}.{k}")
            try:
                new[sect][k] = max(0, int(v))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{sect}.{k} must be an integer")
    for b in BOARDS:
        bd = new["boards"].get(b) or {}
        rewards = bd.get("rewards_city", [])
        if isinstance(rewards, str):
            rewards = [x for x in rewards.replace(";", ",").split(",") if x.strip()]
        try:
            rewards = [max(0, int(float(x))) for x in rewards][:50]
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"boards.{b}.rewards_city must be numbers")
        new["boards"][b] = {"enabled": bool(bd.get("enabled", True)), "rewards_city": rewards}
    for k in list(new["boards"]):
        if k not in BOARDS:
            new["boards"].pop(k)
    if not new["boards"][new["promotion_board"]]["enabled"]:
        raise HTTPException(status_code=400, detail="the promotion rating must be enabled")
    new["enabled"] = bool(new.get("enabled", True))
    await db.admin_settings.update_one({"type": "leagues"}, {"$set": {"type": "leagues", **new}}, upsert=True)
    from core.ttl_cache import invalidate
    invalidate("cfg:leagues")
    return await get_config(db)


# ───────────────────────────── membership ─────────────────────────────
_indexes_ready = False


async def _ensure_indexes(db) -> None:
    global _indexes_ready
    if _indexes_ready:
        return
    _indexes_ready = True
    try:
        await db.league_members.create_index([("user_id", 1), ("week", 1)], unique=True)
        await db.league_members.create_index([("group_id", 1), ("week", 1)])
        await db.league_groups.create_index([("week", 1), ("division", 1), ("finalized", 1)])
        await db.league_history.create_index([("user_id", 1), ("week", -1)])
        await db.transactions.create_index([("tx_type", 1), ("created_at", 1)])     # recount_sales: a week's sales
    except Exception as e:
        logger.warning(f"leagues: index creation failed: {e}")


async def _device_mates(db, uid: str) -> set:
    visitors = await db.fingerprints.distinct("visitor_id", {"user_id": uid, "visitor_id": {"$ne": None}})
    mates = set(await db.fingerprints.distinct("user_id", {"visitor_id": {"$in": visitors}})) if visitors else set()
    try:                                   # + the same app storage on one device (device_watch.py)
        import device_watch as _dw
        mates |= await _dw.same_device_users(db, uid)
    except Exception:  # noqa: BLE001
        pass
    return mates - {uid}


async def ensure_member(db, uid: str, cfg: Optional[Dict] = None) -> Optional[Dict[str, Any]]:
    """The player's row for the current week; joins a group on first activity."""
    cfg = cfg or await get_config(db)
    await _ensure_indexes(db)
    wk = week_key()
    m = await db.league_members.find_one({"user_id": uid, "week": wk}, {"_id": 0})
    if m:
        return m
    u = await db.users.find_one({"id": uid}, {"_id": 0, "id": 1, "league_division": 1, "username": 1})
    if not u:
        return None
    div = int(u.get("league_division", 0) or 0)
    mates = await _device_mates(db, uid)
    group = None
    async for g in db.league_groups.find({"week": wk, "division": div, "finalized": {"$ne": True},
                                          "size": {"$lt": int(cfg["group_size"])}}, {"_id": 0}).sort("created_at", 1):
        if not mates or not (set(g.get("members", [])) & mates):
            group = g
            break
    if not group:
        group = {"id": str(uuid.uuid4()), "week": wk, "division": div, "members": [], "size": 0,
                 "created_at": _now().isoformat()}
        await db.league_groups.insert_one(dict(group))
    res = await db.league_groups.update_one({"id": group["id"], "size": {"$lt": int(cfg["group_size"])}},
                                            {"$addToSet": {"members": uid}, "$inc": {"size": 1}})
    if res.modified_count == 0:            # filled meanwhile — try again with a fresh group
        group = {"id": str(uuid.uuid4()), "week": wk, "division": div, "members": [uid], "size": 1,
                 "created_at": _now().isoformat()}
        await db.league_groups.insert_one(dict(group))
    m = {"user_id": uid, "week": wk, "division": div, "group_id": group["id"],
         "points": 0, "units_sold": 0, "ton_sold": 0.0, "daily": {}, "joined_at": _now().isoformat()}
    try:
        await db.league_members.insert_one(dict(m))
    except Exception:
        m = await db.league_members.find_one({"user_id": uid, "week": wk}, {"_id": 0}) or m
    return m


# ───────────────────────────── scoring ─────────────────────────────
async def add_activity(db, uid: str, action: str, count: int = 1) -> int:
    """Activity points for daily_goal / weekly_goal / shift_start / repair / streak_day."""
    if not uid or count <= 0:
        return 0
    cfg = await get_config(db)
    if not cfg["enabled"] or action not in cfg["points"] or action == "sale_per_0_01_ton":
        return 0
    m = await ensure_member(db, uid, cfg)
    if not m:
        return 0
    day = _day()
    d = (m.get("daily") or {}).get(day, {})
    cap = int(cfg["caps"].get(action, 0))
    allowed = max(0, min(count, cap - int(d.get(action, 0))))
    pts = allowed * int(cfg["points"][action])
    pts = max(0, min(pts, int(cfg["daily_points_cap"]) - int(d.get("points", 0))))
    if allowed <= 0:
        return 0
    await db.league_members.update_one({"user_id": uid, "week": m["week"]},
                                       {"$inc": {"points": pts, f"daily.{day}.{action}": allowed,
                                                 f"daily.{day}.points": pts}})
    return pts


def sale_points_due(ton_day: float, cfg: Dict[str, Any]) -> int:
    """Sale points of ONE day: `sale_per_0_01_ton` per 0.01 GRAM of the day's sales together (not per sale — a lot
    of 0.0099 GRAM used to bring 0 and 0.0272 GRAM 2, so small lots lost most of their points), up to caps.sale."""
    raw = int(math.floor(float(ton_day) / 0.01 + 1e-9)) * int(cfg["points"]["sale_per_0_01_ton"])
    return max(0, min(raw, int(cfg["caps"]["sale"])))


async def _settle_sale_points(db, uid: str, wk: str, day: str, cfg: Dict[str, Any]) -> int:
    """Give the day's sale points that are due and not given yet (within the daily points cap). Safe when two sales
    land at once: the grant is conditional on the sale points already given (retried); other activity of the same
    moment does not spoil it — the day's cap is checked in the same update."""
    cap = int(cfg["daily_points_cap"])
    for _ in range(8):
        m = await db.league_members.find_one({"user_id": uid, "week": wk}, {"_id": 0, f"daily.{day}": 1})
        d = ((m or {}).get("daily") or {}).get(day, {})
        given, day_pts = int(d.get("sale_points", 0) or 0), int(d.get("points", 0) or 0)
        pts = max(0, min(sale_points_due(float(d.get("sale_ton", 0) or 0), cfg) - given, cap - day_pts))
        if pts <= 0:
            return 0
        res = await db.league_members.update_one(
            {"user_id": uid, "week": wk, f"daily.{day}.sale_points": _same(given),
             "$or": [{f"daily.{day}.points": {"$lte": cap - pts}}, {f"daily.{day}.points": None}]},
            {"$inc": {"points": pts, f"daily.{day}.sale_points": pts, f"daily.{day}.points": pts}})
        if res.modified_count:
            return pts
    logger.warning(f"leagues: sale points of {uid} for {day} not settled (busy); the next recount gives them")
    return 0


async def add_sale(db, uid: str, units: int, ton: float, earned: Optional[float] = None) -> int:
    """A sale — to another player or to the City (callers exclude linked accounts).
    `ton` = what the buyer paid (activity points: of the day's sales together); `earned` = what the seller got after
    the sale tax — the rating «Продажи, GRAM» (ton_sold) counts it, so it matches the sales in the seller's history."""
    if not uid or (units <= 0 and ton <= 0):
        return 0
    cfg = await get_config(db)
    if not cfg["enabled"]:
        return 0
    m = await ensure_member(db, uid, cfg)
    if not m:
        return 0
    day = _day()
    await db.league_members.update_one({"user_id": uid, "week": m["week"]},
                                       {"$inc": {"units_sold": int(units),
                                                 "ton_sold": round(float(ton if earned is None else earned), 6),
                                                 f"daily.{day}.sale_ton": round(float(ton), 6)}})
    return await _settle_sale_points(db, uid, m["week"], day, cfg)


# ───────────────────────────── the sales, rebuilt from the ledger ─────────────────────────────
RECOUNT_EVERY_S = 30 * 60
FRESH_S = 120                            # recount_sales leaves a seller who sold this recently to its next run
_last_recount: Dict[str, float] = {}


async def recount_sales(db, wk: Optional[str] = None) -> Dict[str, Any]:
    """«Продано, ед.» (units_sold) and «Продажи, GRAM» (ton_sold) of week `wk` rebuilt for EVERY player from the sales
    ledger — db.transactions `market_purchase`, written by the code that sells before the league hook runs. The live
    hook (add_sale) moves the board at once; this makes it right for everybody (a sale whose hook was lost comes back).
    Same rules as the live hook: a purchase by the City (the City Market, a buyout by the administration) counts like
    a sale to a player; the City's own lots and sales between accounts of one device (device_watch) don't count.
    ton_sold counts what the seller got after the sale tax. Sale points: the day's sales together (sale_points_due) —
    points a day is owed are added (within the caps), never taken away.
    A seller with a sale in the last FRESH_S seconds is left to the next run: that sale's live hook may not have
    landed yet, and a $set now plus its $inc later would count it twice. The other writes are conditional on the
    values read, so a sale whose hook lands meanwhile is never wiped out."""
    import device_watch
    from market_maker import CITY_MARKET_ID
    wk = wk or week_key()
    fresh_after = _now() - timedelta(seconds=FRESH_S)
    cfg = await get_config(db)
    if not cfg["enabled"]:
        return {"week": wk, "skipped": "off"}
    start, end = week_bounds(wk)
    q = {"tx_type": "market_purchase", "status": "completed",
         "seller_id": {"$nin": [CITY_MARKET_ID, None, ""]},
         "$or": [{"created_at": {"$gte": start.isoformat(), "$lt": end.isoformat()}},
                 {"created_at": {"$gte": start, "$lt": end}}]}
    txs = await db.transactions.find(q, {"_id": 0, "seller_id": 1, "buyer_id": 1, "resource_amount": 1,
                                         "amount_ton": 1, "tax": 1, "is_city_market": 1, "is_admin_buyout": 1,
                                         "created_at": 1}).to_list(None)
    refs = {t.get("seller_id") for t in txs} | {t.get("buyer_id") for t in txs}
    refs = [r for r in refs if isinstance(r, str) and r]
    uid_of: Dict[str, str] = {}
    if refs:
        async for u in db.users.find({"$or": [{"id": {"$in": refs}}, {"wallet_address": {"$in": refs}},
                                              {"email": {"$in": refs}}]}, {"_id": 0, "id": 1, "wallet_address": 1, "email": 1}):
            for k in ("id", "wallet_address", "email"):
                if u.get(k):
                    uid_of[u[k]] = u["id"]
    devices: Dict[str, set] = {}                            # seller → the accounts of his devices (one person)
    units: Dict[str, int] = defaultdict(int)
    earned: Dict[str, float] = defaultdict(float)
    gross_day: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))  # seller → MSK day → paid
    fresh: set = set()                                      # sold just now: the live hook may still be on its way
    for t in txs:
        s = uid_of.get(t.get("seller_id"))
        if not s:
            continue
        at = to_aware(t.get("created_at"))
        if at is None or at >= fresh_after:
            fresh.add(s)
        if not (t.get("is_city_market") or t.get("is_admin_buyout")):     # a player bought: not oneself / one device
            b = uid_of.get(t.get("buyer_id"))
            if not b or s == b:
                continue
            if s not in devices:
                devices[s] = await device_watch.same_device_users(db, s)
            if b in devices[s]:
                continue
        units[s] += int(t.get("resource_amount") or 0)
        earned[s] += float(t.get("amount_ton") or 0) - float(t.get("tax") or 0)
        if at is not None:
            gross_day[s][at.astimezone(MSK).date().isoformat()] += float(t.get("amount_ton") or 0)
    rows = {m["user_id"]: m async for m in db.league_members.find(
        {"week": wk}, {"_id": 0, "user_id": 1, "units_sold": 1, "ton_sold": 1, "daily": 1})}
    if wk == week_key():                    # a seller of this week who never opened the leagues joins (as a sale does)
        for uid in units:
            if uid not in rows and uid not in fresh:
                m = await ensure_member(db, uid, cfg)
                if m and m.get("week") == wk:
                    rows[uid] = m
    changed = points_added = 0
    for uid, m in rows.items():
        if uid in fresh:
            continue
        u, e = units.get(uid, 0), round(max(0.0, earned.get(uid, 0.0)), 6)
        if int(m.get("units_sold") or 0) != u or abs(float(m.get("ton_sold") or 0) - e) > 1e-6:
            res = await db.league_members.update_one(
                {"user_id": uid, "week": wk, "units_sold": _same(m.get("units_sold")), "ton_sold": _same(m.get("ton_sold"))},
                {"$set": {"units_sold": u, "ton_sold": e}})
            changed += res.modified_count
        for day, ton_day in gross_day.get(uid, {}).items():     # the sale points each day is owed (never taken away)
            d = (m.get("daily") or {}).get(day) or {}
            ton_day = round(ton_day, 6)
            if abs(float(d.get("sale_ton") or 0) - ton_day) > 1e-9:
                await db.league_members.update_one({"user_id": uid, "week": wk},
                                                   {"$set": {f"daily.{day}.sale_ton": ton_day}})
            elif (sale_points_due(ton_day, cfg) <= int(d.get("sale_points") or 0)
                  or int(d.get("points") or 0) >= int(cfg["daily_points_cap"])):
                continue                    # nothing new for this day
            points_added += await _settle_sale_points(db, uid, wk, day, cfg)
    _last_recount[wk] = time.monotonic()
    return {"week": wk, "sales": len(txs), "sellers": len(units), "changed": changed, "points_added": points_added,
            "left_for_later": len(fresh)}


def _same(v: Any) -> Any:
    """A filter value «still what was read» (0 / missing alike)."""
    return v if v else {"$in": [0, None]}


async def recount_current_if_due(db) -> Optional[Dict[str, Any]]:
    """The current week again every RECOUNT_EVERY_S (the 10-minute league job calls it; the first call right away)."""
    wk = week_key()
    if time.monotonic() - _last_recount.get(wk, -1e9) < RECOUNT_EVERY_S:
        return None
    return await recount_sales(db, wk)


def _spawn(coro) -> None:
    spawn_bg(coro, "league hook")


def activity_bg(uid: str, action: str, count: int = 1) -> None:
    if _DB is not None:
        _spawn(add_activity(_DB, uid, action, count))


def sale_bg(uid: str, units: int, ton: float, earned: Optional[float] = None) -> None:
    if _DB is not None:
        _spawn(add_sale(_DB, uid, units, ton, earned))


# ───────────────────────────── standings ─────────────────────────────
def _rank(members: List[Dict], board: str) -> List[Dict]:
    return sorted(members, key=lambda m: (-float(m.get(board, 0) or 0), m.get("joined_at", "")))


async def group_view(db, uid: str) -> Dict[str, Any]:
    cfg = await get_config(db)
    wk = week_key()
    start, end = week_bounds(wk)
    me = await db.league_members.find_one({"user_id": uid, "week": wk}, {"_id": 0})
    u = await db.users.find_one({"id": uid}, {"_id": 0, "league_division": 1})
    div = int((me or {}).get("division", (u or {}).get("league_division", 0)) or 0)
    out: Dict[str, Any] = {
        "enabled": cfg["enabled"], "week": wk, "ends_at": end.isoformat(),
        "division": div, "division_key": DIVISIONS[div],
        "joined": bool(me), "group_size": cfg["group_size"],
        "promote_count": cfg["promote_count"], "relegate_count": cfg["relegate_count"],
        "promotion_board": cfg["promotion_board"],
        "boards": {b: cfg["boards"][b] for b in BOARDS if cfg["boards"][b]["enabled"]},
        "points_table": cfg["points"], "caps": cfg["caps"], "daily_points_cap": cfg["daily_points_cap"],
        "shield_top_n": cfg["shield_top_n"], "standings": {}, "me": None,
    }
    if me:
        members = await db.league_members.find({"group_id": me["group_id"], "week": wk}, {"_id": 0, "daily": 0}).to_list(500)
        ids = [m["user_id"] for m in members]
        names = {x["id"]: (x.get("username") or "player") async for x in
                 db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "username": 1})}
        for b in out["boards"]:
            ranked = _rank(members, b)
            out["standings"][b] = [{"rank": i + 1, "user_id": m["user_id"], "name": names.get(m["user_id"], "player"),
                                    "value": round(float(m.get(b, 0) or 0), 4), "me": m["user_id"] == uid}
                                   for i, m in enumerate(ranked)]
        out["me"] = {"points": me.get("points", 0), "units_sold": me.get("units_sold", 0),
                     "ton_sold": round(float(me.get("ton_sold", 0) or 0), 4),
                     "ranks": {b: next(r["rank"] for r in out["standings"][b] if r["me"]) for b in out["standings"]}}
    hist = await db.league_history.find({"user_id": uid}, {"_id": 0}).sort("week", -1).limit(6).to_list(6)
    out["history"] = hist
    return out


_REF_FIELDS = ("referrer_id", "invited_by", "ref_by", "partner_ref_id")


async def _friend_ids(db, uid: str) -> set:
    """«Friends» = the people the player invited (referrals) and the one who invited them."""
    out = set()
    async for x in db.users.find({"$or": [{f: uid} for f in _REF_FIELDS]}, {"_id": 0, "id": 1}).limit(2000):
        if x.get("id"):
            out.add(x["id"])
    me = await db.users.find_one({"id": uid}, {"_id": 0, **{f: 1 for f in _REF_FIELDS}}) or {}
    for f in _REF_FIELDS:
        if me.get(f) and me[f] != uid:
            out.add(me[f])
    return out - {uid}


async def division_view(db, uid: str, division: int, q: str = "", limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    """The whole division this week (not only the player's group): every player ranked by the promotion
    rating, a name search, the player's friends, and roughly how much it takes to be promoted
    (the median score of the last promotion place across the division's groups)."""
    cfg = await get_config(db)
    wk = week_key()
    division = max(0, min(len(DIVISIONS) - 1, int(division)))
    board = cfg["promotion_board"]
    members = await db.league_members.find({"week": wk, "division": division}, {"_id": 0, "daily": 0}).to_list(50000)
    ids = [m["user_id"] for m in members]
    names: Dict[str, str] = {}
    for i in range(0, len(ids), 1000):
        async for x in db.users.find({"id": {"$in": ids[i:i + 1000]}}, {"_id": 0, "id": 1, "username": 1}):
            names[x["id"]] = x.get("username") or "player"
    friends = await _friend_ids(db, uid)
    groups: Dict[str, List[Dict]] = {}
    for m in members:
        groups.setdefault(m.get("group_id") or "", []).append(m)
    lines = []
    pc = int(cfg["promote_count"])
    for g in groups.values():
        r = _rank(g, board)
        lines.append(float(r[pc - 1].get(board, 0) or 0) if len(r) >= pc else 0.0)
    lines.sort()
    promote_line = lines[len(lines) // 2] if lines else 0.0
    rows = [{"rank": i + 1, "name": names.get(m["user_id"], "player"),
             "points": m.get("points", 0), "units_sold": m.get("units_sold", 0),
             "ton_sold": round(float(m.get("ton_sold", 0) or 0), 4),
             "me": m["user_id"] == uid, "friend": m["user_id"] in friends}
            for i, m in enumerate(_rank(members, board))]
    my_rank = next((r["rank"] for r in rows if r["me"]), None)
    found = [r for r in rows if q.lower() in r["name"].lower()] if q else rows
    off, lim = max(0, int(offset)), max(1, min(100, int(limit)))
    # friends in every division this week — «where are my friends?»
    friends_all = []
    if friends:
        fm = await db.league_members.find({"week": wk, "user_id": {"$in": list(friends)}},
                                          {"_id": 0, "user_id": 1, "division": 1, "points": 1}).to_list(2000)
        fnames = {}
        async for x in db.users.find({"id": {"$in": [m["user_id"] for m in fm]}}, {"_id": 0, "id": 1, "username": 1}):
            fnames[x["id"]] = x.get("username") or "player"
        friends_all = sorted(({"name": fnames.get(m["user_id"], "player"), "division": int(m.get("division", 0) or 0),
                               "points": m.get("points", 0)} for m in fm),
                             key=lambda f: (-f["division"], -float(f["points"] or 0)))
    return {"division": division, "division_key": DIVISIONS[division], "week": wk, "board": board,
            "players": len(members), "groups": len(groups), "promote_count": pc,
            "promote_line": round(promote_line, 4), "my_rank": my_rank,
            "total": len(found), "offset": off, "rows": found[off:off + lim], "friends": friends_all}


# ───────────────────────────── end of week ─────────────────────────────
async def _notify_result(db, uid: str, title: str, message: str) -> None:
    try:
        from core.notify import notify_user_background
        notify_user_background(db, uid, title=title, message=message, type_key="league_result", priority="info")
    except Exception as e:
        logger.debug(f"league notify failed: {e}")


async def finalize_week(db, wk: str) -> Dict[str, Any]:
    """Rewards, shields, promotion / relegation for every group of week `wk`."""
    cfg = await get_config(db)
    from routes.tasks import credit_task_reward_bonus
    stats = {"groups": 0, "members": 0, "rewards_city": 0, "promoted": 0, "relegated": 0}
    async for g in db.league_groups.find({"week": wk, "finalized": {"$ne": True}}, {"_id": 0}):
        # claim the group so two workers never pay twice
        res = await db.league_groups.update_one({"id": g["id"], "finalized": {"$ne": True}},
                                                {"$set": {"finalized": True, "finalized_at": _now().isoformat()}})
        if res.modified_count == 0:
            continue
        members = await db.league_members.find({"group_id": g["id"], "week": wk}, {"_id": 0}).to_list(500)
        if not members:
            continue
        stats["groups"] += 1
        stats["members"] += len(members)
        ranks: Dict[str, Dict[str, int]] = {m["user_id"]: {} for m in members}
        paid: Dict[str, int] = {m["user_id"]: 0 for m in members}
        for b in BOARDS:
            if not cfg["boards"][b]["enabled"]:
                continue
            ranked = _rank(members, b)
            rewards = cfg["boards"][b]["rewards_city"]
            for i, m in enumerate(ranked):
                ranks[m["user_id"]][b] = i + 1
                # a reward needs a real result on that rating (no prizes for 0)
                if i < len(rewards) and rewards[i] > 0 and float(m.get(b, 0) or 0) > 0:
                    await credit_task_reward_bonus(db, m["user_id"], rewards[i],
                                                   f"League {wk}: place {i + 1} ({b})", tx_type="league_reward")
                    paid[m["user_id"]] += rewards[i]
                    stats["rewards_city"] += rewards[i]
        # streak shields for the top N of the points rating
        if cfg["shield_top_n"] > 0 and cfg["boards"]["points"]["enabled"]:
            try:
                import comeback
                for m in _rank(members, "points")[:cfg["shield_top_n"]]:
                    if float(m.get("points", 0) or 0) > 0:
                        await comeback.add_shields(m["user_id"], 1, db=db)   # the league's own db, not a cached one
            except Exception as e:
                logger.warning(f"league shields failed: {e}")
        # promotion / relegation
        pb = cfg["promotion_board"]
        ranked = _rank(members, pb)
        n = len(ranked)
        for i, m in enumerate(ranked):
            div = int(m.get("division", 0) or 0)
            move = "stay"
            active = float(m.get(pb, 0) or 0) > 0
            if i < cfg["promote_count"] and active and div < len(DIVISIONS) - 1:
                div += 1
                move = "up"
                stats["promoted"] += 1
            elif i >= n - cfg["relegate_count"] and n > cfg["promote_count"] and div > 0:
                div -= 1
                move = "down"
                stats["relegated"] += 1
            await db.users.update_one({"id": m["user_id"]}, {"$set": {"league_division": div}})
            if i < 5 and active:
                try:
                    import city_pass
                    await city_pass.add_xp(db, m["user_id"], "league_top", 1)
                except Exception:
                    pass
            await db.league_history.insert_one({
                "user_id": m["user_id"], "week": wk, "group_id": g["id"], "division": int(m.get("division", 0) or 0),
                "new_division": div, "move": move, "ranks": ranks[m["user_id"]], "reward_city": paid[m["user_id"]],
                "points": m.get("points", 0), "units_sold": m.get("units_sold", 0),
                "ton_sold": round(float(m.get("ton_sold", 0) or 0), 4), "at": _now().isoformat(),
            })
            r = ranks[m["user_id"]]
            parts = [f"очки — {r['points']}-е" if "points" in r else None,
                     f"продано ед. — {r['units_sold']}-е" if "units_sold" in r else None,
                     f"сумма продаж — {r['ton_sold']}-е" if "ton_sold" in r else None]
            mv = {"up": f"Вы поднялись в {DIVISION_NAMES_RU[div]}!", "down": f"Вы опустились в {DIVISION_NAMES_RU[div]}.",
                  "stay": f"Вы остаётесь в дивизионе {DIVISION_NAMES_RU[div]}."}[move]
            await _notify_result(db, m["user_id"], "🏆 Итоги недели в лиге",
                                 f"Места: {', '.join(p for p in parts if p)}. {mv}"
                                 + (f" Награда: +{paid[m['user_id']]} $CITY на бонусный баланс." if paid[m["user_id"]] else ""))
    if stats["groups"]:
        logger.info(f"🏆 league week {wk} finalized: {stats}")
    return stats


async def finalize_due(db) -> Dict[str, Any]:
    """Finalize every past week that still has open groups (scheduled job)."""
    cur = week_key()
    out = {}
    for wk in await db.league_groups.distinct("week", {"finalized": {"$ne": True}}):
        if wk < cur:
            try:                            # the sales of the week as the ledger has them — before the prizes
                await recount_sales(db, wk)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"league recount {wk} failed: {e}")
            out[wk] = await finalize_week(db, wk)
    try:
        r = await recount_current_if_due(db)
        if r and r.get("changed"):
            logger.info(f"leagues: sales of {r['week']} recounted from the ledger: {r}")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"league recount failed: {e}")
    return out


# ───────────────────────────── analytics ─────────────────────────────
async def analytics(db) -> Dict[str, Any]:
    wk = week_key()
    members = await db.league_members.find({"week": wk}, {"_id": 0, "daily": 0}).to_list(100000)
    by_div = [0] * len(DIVISIONS)
    for m in members:
        by_div[int(m.get("division", 0) or 0)] += 1
    n = len(members)
    # 7-day retention: players active last week — members vs non-members, active again this week
    start, end = week_bounds(wk)
    prev_start = start - timedelta(days=7)
    prev_wk = week_key(prev_start + timedelta(hours=12))

    def days(a, b):
        out, d = [], a.astimezone(MSK).date()
        while d < b.astimezone(MSK).date():
            out.append(d.isoformat())
            d += timedelta(days=1)
        return out
    prev_active = set(await db.user_active_days.distinct("user_id", {"day": {"$in": days(prev_start, start)}}))
    now_active = set(await db.user_active_days.distinct("user_id", {"day": {"$in": days(start, end)}}))
    prev_members = set(await db.league_members.distinct("user_id", {"week": prev_wk}))
    pm, pn = prev_active & prev_members, prev_active - prev_members
    rt = lambda s: round(100.0 * len(s & now_active) / len(s), 1) if s else None  # noqa: E731
    rewards = await db.transactions.find({"tx_type": "league_reward"}, {"_id": 0, "reward_city": 1}).to_list(100000)
    return {
        "week": wk, "ends_at": end.isoformat(), "participants": n,
        "by_division": [{"division": DIVISION_NAMES_RU[i], "players": c} for i, c in enumerate(by_div)],
        "groups": await db.league_groups.count_documents({"week": wk}),
        "avg_points": round(sum(m.get("points", 0) for m in members) / n, 1) if n else 0,
        "units_sold": sum(int(m.get("units_sold", 0) or 0) for m in members),
        "ton_sold": round(sum(float(m.get("ton_sold", 0) or 0) for m in members), 4),
        "retention_prev_week": {"members_pct": rt(pm), "members": len(pm), "non_members_pct": rt(pn), "non_members": len(pn)},
        "rewards_city_total": round(sum(float(r.get("reward_city", 0) or 0) for r in rewards), 2),
        "config": await get_config(db),
    }


# ───────────────────────────── API ─────────────────────────────
def create_leagues_router(db, get_current_user, get_current_admin) -> APIRouter:
    init(db)
    root = APIRouter()
    r = APIRouter(prefix="/api/leagues", tags=["leagues"])
    a = APIRouter(prefix="/api/admin/leagues", tags=["leagues-admin"])

    @r.get("/me")
    async def me(current_user=Depends(get_current_user)):
        return await group_view(db, current_user.id)

    @r.get("/division/{division}")
    async def division(division: int, q: str = "", limit: int = 50, offset: int = 0, current_user=Depends(get_current_user)):
        return await division_view(db, current_user.id, division, q=q[:40], limit=limit, offset=offset)

    @r.post("/join")
    async def join(current_user=Depends(get_current_user)):
        cfg = await get_config(db)
        if not cfg["enabled"]:
            raise HTTPException(status_code=400, detail="Leagues are disabled")
        await ensure_member(db, current_user.id, cfg)
        return await group_view(db, current_user.id)

    @a.get("/config")
    async def a_get(_=Depends(get_current_admin)):
        return await get_config(db)

    @a.put("/config")
    async def a_put(patch: Dict[str, Any], _=Depends(get_current_admin)):
        return await save_config(db, patch)

    @a.get("/analytics")
    async def a_analytics(_=Depends(get_current_admin)):
        return await analytics(db)

    @a.post("/finalize")
    async def a_finalize(week: Optional[str] = None, _=Depends(get_current_admin)):
        """Finalize past weeks now (or one given week)."""
        return await finalize_week(db, week) if week else await finalize_due(db)

    root.include_router(r)
    root.include_router(a)
    return root
