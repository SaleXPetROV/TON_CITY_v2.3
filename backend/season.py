"""Seasons — admin «Сезоны»: a contest of about a month (the first one: «Новогодний сезон»).

Points come ONLY from actions the project earns real money on (the admin picks which, `sources`), counted from the
REAL part of the money a player spends or receives (what was paid with the bonus balance gives nothing):
    points = real GRAM × rate,  rate = the admin's «очков за 1000 $CITY» (1000 $CITY = 1 GRAM).
    • market_buy  — buying resources on the market (from players and from the City), the real part of the price;
    • market_sell — selling resources to PLAYERS (the real part the buyer paid; selling to the City gives nothing —
                    the City pays with real money, the project loses on it); deals between accounts of one device
                    give nothing to either side; cycles are excluded and each player counterparty is capped at 10%;
    • repair, business_upgrade, land, delivery_speedup, arcade_record — the real part of what was paid (from the
      platform ledger, ledger.record → on_ledger). Building a business, City Pass Premium and creating an alliance
      give no points (owner, 6 Dec 2026) — their charges still go to the pool like every other charge.
The prize pool = seed + pool_pct % of ALL the project's charges of the season (every «in» entry of the platform
ledger, real part; Founder Pass deals are investments, not charges, and do not count). It grows with every charge
and is pushed live to every open app (run_pool_live → {"type": "season_pool"} over the shared socket).
Invited friends: the inviter gets points for a friend only once the friend met the admin's conditions (registered
during the season, another device, deposited ≥ X GRAM in the season, spent ≥ Y GRAM real money in the season) —
then `points_activation` at once and `share_pct` % of the friend's points (the friend keeps his own).
Prizes: tiers of places → % of the pool per place (to the MAIN, real balance — owner, 6 Dec 2026; a ledger
«season_prize» expense) and a skin (skin_perks.grant: the skin belongs to the player). A place needs `min_points`;
the prize is the place's whole share, never cut to what the player spent (owner, 6 Dec 2026). The admin watches the standings during the
season (can exclude a player). The switch «Сезон включён» turns counting and the season page on and off.
Payout requires manual approval of the final ranking, even when automatic execution is enabled.
"""
from __future__ import annotations

import asyncio
import html
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from core.bg import spawn_bg
from core import season_market
from core.wallet import digest
from core.dtutils import to_aware
from core.timeutil import MSK

logger = logging.getLogger(__name__)


def _city(ton: float) -> str:
    """A GRAM amount as the player reads it, in $CITY (1 GRAM = 1000): 1089.6, 1234000 — never 1.234e+06."""
    return f"{round(float(ton) * 1000, 2):.2f}".rstrip("0").rstrip(".")

SEASONS, POINTS, EVENTS = "seasons", "season_points", "season_events"

# source → (Russian label for the admin, what is counted)
SOURCES: Dict[str, Dict[str, Any]] = {
    "market_buy":        {"ru": "Покупка ресурсов на рынке (у игроков и у Города)", "dir": "spend"},
    "market_sell":       {"ru": "Продажа ресурсов игрокам (не Городу)", "dir": "receive"},
    "repair":            {"ru": "Ремонт бизнесов", "dir": "spend", "ledger": ["repair"]},
    "business_upgrade":  {"ru": "Улучшение бизнесов", "dir": "spend", "ledger": ["business_upgrade"]},
    "land":              {"ru": "Покупка участков и бизнесов у Города", "dir": "spend", "ledger": ["land_sale", "zero_business"]},
    "delivery_speedup":  {"ru": "Ускорение доставки", "dir": "spend", "ledger": ["delivery_speedup"]},
    "arcade_record":     {"ru": "Игры: рекорд в рейтинг", "dir": "spend", "ledger": ["arcade_record"]},
}
LEDGER_SOURCE = {k: src for src, d in SOURCES.items() for k in d.get("ledger", [])}
POOL_EXCLUDE = {"founder_pass_sale", "founder_payout_back",          # investments, not charges
                "credit_repaid",                                     # a loan coming back (mostly its own body)
                "city_market_sale"}                                  # the City reselling its stock: treasury, not profit
THEMES = ("new_year",)
MAX_PLACE = 500
FINISH_IDLE_S = 15.0                                                 # the auto-finish loop looks at least this often
PAYING_STALE_MIN = 10                                                # a payout older than this was cut off

_DB = None
_active: Dict[str, Any] = {"at": 0.0, "doc": None}                  # the season the hooks count for (3 s cache)


def init(db) -> None:
    global _DB
    _DB = db


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ───────────────────────────── configuration ─────────────────────────────
def new_year_template(now: Optional[datetime] = None) -> Dict[str, Any]:
    """The New Year season as the admin first sees it: 15 Dec 00:00 – 14 Jan 23:59 MSK, 20 % of the charges."""
    now = (now or _now()).astimezone(MSK)
    start = datetime(now.year, 12, 15, tzinfo=MSK)
    if start < now:
        start = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = datetime(start.year + (1 if start.month == 12 else 0), 1, 15, tzinfo=MSK)
    if end <= start + timedelta(days=7):
        end = start + timedelta(days=31)
    tiers = [(1, 1, 15), (2, 2, 10), (3, 3, 7), (4, 4, 5), (5, 5, 4), (6, 10, 2.8),
             (11, 20, 1.5), (21, 40, 0.9), (41, 60, 0.6)]
    return {
        "name": f"Новогодний сезон {start.year}/{str(start.year + 1)[-2:]}", "theme": "new_year",
        "starts_at": start.astimezone(timezone.utc).isoformat(), "ends_at": end.astimezone(timezone.utc).isoformat(),
        "pool_pct": 20.0, "seed_ton": 0.0,
        "sources": {k: {"on": True, "rate": 100.0} for k in SOURCES},
        "referral": {"on": True, "points_activation": 300.0, "share_pct": 50.0, "joined_in_season": True,
                     "min_deposit_ton": 1.0, "min_spend_ton": 0.3},
        "rewards": [{"from": a, "to": b, "pct_each": p, "skin_group": ""} for a, b, p in tiers],
        "min_points": 100.0,
        "auto_payout": True,
    }


def _num(v: Any, lo: float, hi: float, name: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{name}: нужно число")
    if not lo <= x <= hi:
        raise HTTPException(status_code=400, detail=f"{name}: от {lo:g} до {hi:g}")
    return round(x, 6)


def _when(v: Any, name: str) -> str:
    """An ISO time; one without a zone is MSK (the admin's datetime-local field)."""
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return (d if d.tzinfo else d.replace(tzinfo=MSK)).astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
    d = to_aware(v)
    if not d:
        raise HTTPException(status_code=400, detail=f"{name}: неверная дата")
    return d.astimezone(timezone.utc).isoformat()


async def clean_config(db, body: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    """The admin's season settings, validated (unknown keys dropped)."""
    c = {**base, **{k: v for k, v in (body or {}).items() if k in base}}
    out: Dict[str, Any] = {"name": str(c.get("name") or "Сезон").strip()[:80],
                           "theme": c.get("theme") if c.get("theme") in THEMES else "new_year"}
    out["starts_at"], out["ends_at"] = _when(c.get("starts_at"), "Начало"), _when(c.get("ends_at"), "Конец")
    if to_aware(out["ends_at"]) <= to_aware(out["starts_at"]) + timedelta(hours=1):
        raise HTTPException(status_code=400, detail="Конец сезона должен быть позже начала")
    out["pool_pct"] = _num(c.get("pool_pct"), 0, 100, "Доля фонда, %")
    out["seed_ton"] = _num(c.get("seed_ton") or 0, 0, 1_000_000, "Стартовый фонд")
    src_in = c.get("sources") or {}
    out["sources"] = {}
    for k in SOURCES:
        s = src_in.get(k) or {}
        out["sources"][k] = {"on": bool(s.get("on")), "rate": _num(s.get("rate") or 0, 0, 1_000_000, f"Очки за 1000 $CITY ({SOURCES[k]['ru']})")}
    if not any(s["on"] and s["rate"] > 0 for s in out["sources"].values()):
        raise HTTPException(status_code=400, detail="Выберите хотя бы одно действие, за которое начисляются очки")
    r = c.get("referral") or {}
    out["referral"] = {"on": bool(r.get("on")),
                       "points_activation": _num(r.get("points_activation") or 0, 0, 1_000_000, "Очки за активацию друга"),
                       "share_pct": _num(r.get("share_pct") or 0, 0, 100, "Доля очков друга, %"),
                       "joined_in_season": bool(r.get("joined_in_season")),
                       "min_deposit_ton": _num(r.get("min_deposit_ton") or 0, 0, 100_000, "Пополнение друга, GRAM"),
                       "min_spend_ton": _num(r.get("min_spend_ton") or 0, 0, 100_000, "Траты друга, GRAM")}
    groups = set(await db.business_skins.distinct("group_key"))
    tiers, total, prev_to = [], 0.0, 0
    for t in sorted(c.get("rewards") or [], key=lambda x: int(_num(x.get("from"), 1, MAX_PLACE, "Место «с»"))):
        a, b = int(_num(t.get("from"), 1, MAX_PLACE, "Место «с»")), int(_num(t.get("to"), 1, MAX_PLACE, "Место «по»"))
        if b < a or a <= prev_to:
            raise HTTPException(status_code=400, detail=f"Места {a}–{b}: диапазоны не должны пересекаться")
        pct = _num(t.get("pct_each") or 0, 0, 100, f"Места {a}–{b}: % фонда")
        skin = str(t.get("skin_group") or "")
        if skin and skin not in groups:
            raise HTTPException(status_code=400, detail=f"Места {a}–{b}: нет группы скинов «{skin}»")
        tiers.append({"from": a, "to": b, "pct_each": pct, "skin_group": skin})
        total += pct * (b - a + 1)
        prev_to = b
    if total > 100 + 1e-6:
        raise HTTPException(status_code=400, detail=f"Награды за все места — {total:g}% фонда, больше 100%")
    out["rewards"] = tiers
    out["min_points"] = _num(c.get("min_points") or 0, 0, 1e9, "Минимум очков для приза")
    out["auto_payout"] = c.get("auto_payout") is not False
    return out


def phase(s: Dict[str, Any], now: Optional[datetime] = None) -> str:
    """draft | upcoming | active | ended (results under review) | paid | cancelled."""
    st = s.get("status")
    if st in ("draft", "paid", "cancelled"):
        return st
    now = now or _now()
    if now < to_aware(s["starts_at"]):
        return "upcoming"
    return "active" if now < to_aware(s["ends_at"]) else "ended"


def pool_ton(s: Dict[str, Any]) -> float:
    return round(float(s.get("seed_ton") or 0) + float(s.get("pool_pct") or 0) / 100.0 * float(s.get("revenue_real_ton") or 0), 6)


async def active_season(db, fresh: bool = False) -> Optional[Dict[str, Any]]:
    """The published season running now (the hooks count only for it)."""
    if not fresh and time.monotonic() - _active["at"] < 3 and _active.get("db") is db:
        doc = _active["doc"]
    else:
        now = _now().isoformat()
        doc = await db[SEASONS].find_one({"status": "published", "starts_at": {"$lte": now}, "ends_at": {"$gt": now}},
                                         {"_id": 0})
        _active.update(at=time.monotonic(), doc=doc, db=db)
    if doc and phase(doc) != "active":
        return None
    return doc


def _forget_active() -> None:
    _active["at"] = 0.0


async def visible_season(db) -> Optional[Dict[str, Any]]:
    """What players see: the running / next season, or the last one for 7 days after its end."""
    now = _now()
    cands = await db[SEASONS].find({"status": {"$in": ["published", "paying", "paid"]},
                                    "ends_at": {"$gt": (now - timedelta(days=7)).isoformat()}},
                                   {"_id": 0}).sort("starts_at", 1).to_list(20)
    for s in cands:                                     # the running one first, then the next, then the last ended
        if phase(s, now) == "active":
            return s
    up = [s for s in cands if phase(s, now) == "upcoming"]
    if up:
        return up[0]
    return cands[-1] if cands else None


# ───────────────────────────── points ─────────────────────────────
async def _user(db, ref: Any) -> Optional[Dict[str, Any]]:
    if not ref or not isinstance(ref, str):
        return None
    u = await db.users.find_one({"id": ref}, {"_id": 0})
    if not u:
        u = await db.users.find_one({"$or": [{"wallet_address": ref}, {"email": ref}]}, {"_id": 0})
    return u if u and u.get("id") else None


async def _claim(db, key: str, season_id: str) -> bool:
    """Exactly once per key (a ledger entry, a deal side, a referral step, a payout)."""
    try:
        await db[EVENTS].insert_one({"_id": key, "season_id": season_id, "at": _now().isoformat()})
        return True
    except DuplicateKeyError:
        return False


async def _inc(db, sid: str, uid: str, pts: float, source: str, real_ton: float) -> None:
    spent = real_ton if (SOURCES.get(source) or {}).get("dir") == "spend" else 0.0     # a sale is not spending
    upd = {"$inc": {"points": round(pts, 2), f"by_source.{source}": round(pts, 2), "spent_real_ton": round(spent, 9)},
           "$set": {"updated_at": _now().isoformat()}, "$setOnInsert": {"joined_at": _now().isoformat()}}
    for _ in range(2):                                   # two first upserts at once: the loser retries as an update
        try:
            await db[POINTS].update_one({"season_id": sid, "user_id": uid}, upd, upsert=True)
            return
        except DuplicateKeyError:
            continue


async def add_points(db, user_ref: Any, source: str, real_ton: float, key: str,
                     season: Optional[Dict[str, Any]] = None) -> float:
    """Points for one counted action (idempotent by `key`). Returns the points given."""
    if source in ("market_buy", "market_sell"):
        return 0.0  # trading scores only come from the settlement journal
    s = season or await active_season(db)
    if not s:
        return 0.0
    src = (s.get("sources") or {}).get(source) or {}
    real_ton = max(0.0, float(real_ton or 0))
    pts = round(real_ton * float(src.get("rate") or 0), 2) if src.get("on") else 0.0
    if pts <= 0:
        return 0.0
    u = await _user(db, user_ref)
    if not u or u.get("is_admin") is True:
        return 0.0
    if not await _claim(db, f"{s['id']}:{key}:{u['id']}", s["id"]):
        return 0.0
    await _inc(db, s["id"], u["id"], pts, source, real_ton)
    try:
        await _referral(db, s, u, pts, key)
    except Exception as e:  # noqa: BLE001 — the friend's own points are already counted
        logger.warning(f"season referral step failed: {e}")
    return pts


async def _linked(db, a: str, b: str) -> bool:
    try:
        import device_watch
        return b in await device_watch.same_device_users(db, a)
    except Exception:  # noqa: BLE001
        return False


async def on_market(db, tx):
    """Attach scoring evidence to a server receipt. No balance or points are changed here."""
    if tx.get("tx_type") != "market_purchase" or tx.get("status") != "completed":
        return
    await season_market.snapshot(db, await active_season(db, fresh=True), tx)


async def on_ledger(db, entry: Dict[str, Any]) -> None:
    """A platform-ledger entry (ledger.record): the pool grows by its real part; a counted kind gives points."""
    if entry.get("dir") != "in" or entry.get("external"):
        return
    s = await active_season(db)
    if not s:
        return
    real = float(entry.get("real_ton") or 0)
    if real > 0 and entry.get("kind") not in POOL_EXCLUDE:
        await db[SEASONS].update_one({"id": s["id"], "status": "published"}, {"$inc": {"revenue_real_ton": round(real, 9)}})
    src = LEDGER_SOURCE.get(entry.get("kind"))
    if src and entry.get("user_id") and entry.get("id"):
        await add_points(db, entry["user_id"], src, real, f"led:{entry['id']}", s)


def on_ledger_bg(db, entry: Dict[str, Any]) -> None:
    spawn_bg(on_ledger(db, entry), "season ledger hook")


# ───────────────────────────── invited friends ─────────────────────────────
async def _referrer_of(db, u: Dict[str, Any]) -> Optional[str]:
    cands = [u.get("referrerId")] if u.get("referrerId") else []
    try:
        from routes.partner_programs import user_referrer_ids
        cands += [c for c in user_referrer_ids(u) if c not in cands]
    except Exception:  # noqa: BLE001
        pass
    for c in cands:
        r = await _user(db, str(c))
        if r and r["id"] != u["id"]:
            return r["id"]
    return None


async def _deposited_since(db, u: Dict[str, Any], since: str) -> float:
    ids = [x for x in (u.get("id"), u.get("wallet_address"), u.get("email")) if x]
    tot = 0.0
    async for t in db.transactions.find({"user_id": {"$in": ids}, "status": "completed", "created_at": {"$gte": since},
                                         "$or": [{"tx_type": "deposit"}, {"type": "deposit"}]}, {"_id": 0, "amount_ton": 1}):
        tot += float(t.get("amount_ton") or 0)
    return tot


async def _referral(db, s: Dict[str, Any], u: Dict[str, Any], pts: float, key: str) -> None:
    """The friend `u` just got `pts`: the inviter gets his share once the friend met the season's conditions."""
    r = s.get("referral") or {}
    if not r.get("on"):
        return
    sid, uid = s["id"], u["id"]
    row = await db[POINTS].find_one({"season_id": sid, "user_id": uid}, {"_id": 0, "ref": 1, "points": 1, "spent_real_ton": 1, "market_v2": 1}) or {}
    ref = row.get("ref") or {}
    if ref.get("state") == "none":
        return
    share = float(r.get("share_pct") or 0) / 100.0
    if ref.get("state") == "active":
        await _ref_share(db, sid, uid, share)
        return
    not_active = {"season_id": sid, "user_id": uid, "ref.state": {"$ne": "active"}}   # another call may have activated it
    referrer = ref.get("referrer") or await _referrer_of(db, u)
    if not referrer:
        await db[POINTS].update_one(not_active, {"$set": {"ref": {"state": "none"}}})
        return
    ru = await _user(db, referrer)
    if (not ru or ru.get("is_admin") is True
            or (r.get("joined_in_season") and (to_aware(u.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc))
                < to_aware(s["starts_at"])) or await _linked(db, uid, referrer)):
        await db[POINTS].update_one(not_active, {"$set": {"ref": {"state": "none", "referrer": referrer}}})
        return
    if (float(row.get("spent_real_ton") or 0) - row.get("market_v2", {}).get("spent", 0) + 1e-9 < float(r.get("min_spend_ton") or 0)
            or await _deposited_since(db, u, s["starts_at"]) + 1e-9 < float(r.get("min_deposit_ton") or 0)):
        await db[POINTS].update_one(not_active, {"$set": {"ref": {"state": "pending", "referrer": referrer}}})
        return
    if not await _claim(db, f"{sid}:refact:{uid}", sid):
        await _ref_share(db, sid, uid, share)            # another call activates him: its share read covers these points
        return
    await db[POINTS].update_one({"season_id": sid, "user_id": uid},
                                {"$set": {"ref": {"state": "active", "referrer": referrer, "at": _now().isoformat(), "counted": 0.0}}})
    act = round(float(r.get("points_activation") or 0), 2)
    if act > 0:
        await _inc(db, sid, referrer, act, "referral", 0.0)
    await db[POINTS].update_one({"season_id": sid, "user_id": referrer}, {"$inc": {"ref_friends": 1}})
    await _ref_share(db, sid, uid, share)


async def _ref_share(db, sid: str, uid: str, share: float) -> None:
    """The inviter's share of the friend's points not yet shared: `ref.counted` moves forward by compare-and-set, so
    actions counted at the same moment never share the same points twice and never lose any."""
    for _ in range(8):
        row = await db[POINTS].find_one({"season_id": sid, "user_id": uid}, {"_id": 0, "ref": 1, "points": 1, "market_v2": 1}) or {}
        ref = row.get("ref") or {}
        if ref.get("state") != "active" or not ref.get("referrer"):
            return
        pts = round(float(row.get("points") or 0) - row.get("market_v2", {}).get("units", 0) / 100, 2)
        done = ref.get("counted")
        if pts <= float(done or 0):
            return
        hit = await db[POINTS].update_one({"season_id": sid, "user_id": uid, "ref.state": "active", "ref.counted": done},
                                          {"$set": {"ref.counted": pts}})
        if hit.modified_count:
            give = round((pts - float(done or 0)) * share, 2)
            if give > 0:
                await _inc(db, sid, ref["referrer"], give, "referral", 0.0)
            return


# ───────────────────────────── standings, pool, prizes ─────────────────────────────
async def recount_revenue(db, s: Dict[str, Any]) -> float:
    """The season's charges again from the platform ledger (the pool's exact base)."""
    tot = 0.0
    q = {"dir": "in", "external": {"$ne": True}, "kind": {"$nin": list(POOL_EXCLUDE)},
         "created_at": {"$gte": s["starts_at"], "$lt": s["ends_at"]}}
    off = [{"created_at": {"$gte": p["from"], "$lt": p["to"]}} for p in s.get("off_periods") or []]
    if off:                                              # while the admin had it switched off nothing counted live either
        q["$nor"] = off
    async for e in db.platform_ledger.find(q, {"_id": 0, "real_ton": 1}):
        tot += float(e.get("real_ton") or 0)
    tot = round(tot, 9)
    await db[SEASONS].update_one({"id": s["id"]}, {"$set": {"revenue_real_ton": tot}})
    return tot


async def _ranked(db, sid: str, limit: int) -> List[Dict[str, Any]]:
    rows = await db[POINTS].find({"season_id": sid, "disq": {"$ne": True}, "points": {"$gt": 0}}, {"_id": 0}) \
        .sort([("points", -1), ("updated_at", 1), ("user_id", 1)]).limit(limit).to_list(limit)
    ids = [r["user_id"] for r in rows]
    names = {x["id"]: (x.get("username") or "player")
             async for x in db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "username": 1})} if ids else {}
    for i, r in enumerate(rows):
        r["place"], r["name"] = i + 1, names.get(r["user_id"], "player")
    return rows


async def _points_at(db, sid: str, place: int) -> Optional[float]:
    """The points of whoever holds `place` now (None: nobody yet) — the prize zone's edge."""
    if place < 1:
        return None
    rows = await db[POINTS].find({"season_id": sid, "disq": {"$ne": True}, "points": {"$gt": 0}}, {"_id": 0, "points": 1}) \
        .sort([("points", -1), ("updated_at", 1), ("user_id", 1)]).skip(place - 1).limit(1).to_list(1)
    return float(rows[0]["points"]) if rows else None


def tier_of(s: Dict[str, Any], place: int) -> Optional[Dict[str, Any]]:
    return next((t for t in s.get("rewards") or [] if t["from"] <= place <= t["to"]), None)


def last_place(s: Dict[str, Any]) -> int:
    return max([t["to"] for t in s.get("rewards") or []] or [0])


def prize_for(s: Dict[str, Any], place: int, row: Optional[Dict[str, Any]], pool: float) -> Dict[str, Any]:
    t = tier_of(s, place)
    if not t:
        return {"prize_ton": 0.0, "skin_group": "", "eligible": False}
    ok = bool(row) and float(row.get("points") or 0) >= float(s.get("min_points") or 0)
    ton = round(pool * t["pct_each"] / 100.0, 6)
    return {"prize_ton": ton if ok else 0.0, "share_ton": ton, "skin_group": t.get("skin_group") or "", "eligible": ok}


async def payout_preview(db, s: Dict[str, Any]) -> Dict[str, Any]:
    pool = pool_ton(s)
    rows = await _ranked(db, s["id"], max(60, last_place(s)))
    out, total = [], 0.0
    for r in rows:
        p = prize_for(s, r["place"], r, pool)
        total += p["prize_ton"]
        out.append({"place": r["place"], "user_id": r["user_id"], "name": r["name"], "points": r.get("points", 0),
                    "spent_real_ton": round(float(r.get("spent_real_ton") or 0), 6), **p})
    return {"pool_ton": pool, "rows": out, "total_prize_ton": round(total, 6), "kept_ton": round(max(0.0, pool - total), 6)}


async def final_preview(db, s):
    if s.get("payout_snapshot"):
        return {**s["payout_snapshot"], "approved": True}
    if phase(s) != "ended" or s["status"] != "published":
        raise HTTPException(409, "Проверка доступна после окончания сезона")
    stats = await season_market.rebuild(db, s)
    s["revenue_real_ton"] = await recount_revenue(db, s)
    result = await payout_preview(db, s)
    result["market_audit"] = stats
    result["review_id"] = digest([s["id"], result])
    result["approved"] = (s.get("review") or {}).get("review_id") == result["review_id"]
    return result


async def approve(db, sid, review_id, actor):
    s = await db[SEASONS].find_one({"id": sid, "status": "published"})
    if not s or not actor or actor == "auto" or s.get("payout_snapshot"):
        raise HTTPException(409, "Проверка недоступна")
    preview = await final_preview(db, s)
    if review_id != preview["review_id"]:
        raise HTTPException(409, "Рейтинг изменился. Обновите предпросмотр")
    approval = {"review_id": review_id, "by": actor, "at": _now().isoformat(),
                "users": [r["user_id"] for r in preview["rows"]]}
    saved = await db[SEASONS].update_one({"id": sid, "status": "published", "payout_snapshot": {"$exists": False}},
                                         {"$set": {"review": approval}})
    if not saved.matched_count:
        raise HTTPException(409, "Сезон закрыт")
    return {**preview, "approved": True}


async def pay(db, sid: str, admin_id: str = "") -> Dict[str, Any]:
    """Prizes of an ended season: money to the main (real) balance and the skins (each place exactly once)."""
    s = await db[SEASONS].find_one({"id": sid}, {"_id": 0})
    if not s or phase(s) != "ended":
        raise HTTPException(status_code=400, detail="Выплатить можно только после окончания сезона")
    snapshot = s.get("payout_snapshot")
    if not snapshot:
        if not s.get("review"):
            raise HTTPException(409, "Сначала проверьте рейтинг и подтвердите список")
        snapshot = await final_preview(db, s)
        if not snapshot["approved"]:
            raise HTTPException(409, "Изменились призы или рейтинг. Нужна повторная проверка")
    stale = (_now() - timedelta(minutes=PAYING_STALE_MIN)).isoformat()   # a payout cut off mid-way may be resumed
    claim = {"id": sid, "$or": [{"status": "published"}, {"status": "paying", "paying_at": {"$lt": stale}}]}
    claim["review.review_id"] = snapshot["review_id"]
    claim["payout_snapshot"] = s.get("payout_snapshot")
    if not (await db[SEASONS].update_one(claim, {"$set": {"status": "paying", "payout_snapshot": snapshot,
                                                          "paying_at": _now().isoformat()}})).modified_count:
        raise HTTPException(status_code=409, detail="Сезон уже выплачивается или выплачен")
    try:
        report = await _pay_all(db, await db[SEASONS].find_one({"id": sid}, {"_id": 0}), admin_id)
    except Exception:
        # each winner is paid at most once (the claims), so pressing «Выплатить» again finishes the rest
        await db[SEASONS].update_one({"id": sid, "status": "paying"}, {"$set": {"status": "published"}, "$unset": {"paying_at": ""}})
        raise
    _forget_active()
    return report


async def _pay_all(db, s: Dict[str, Any], admin_id: str) -> Dict[str, Any]:
    import ledger
    import skin_perks
    sid = s["id"]
    prev = s["payout_snapshot"]
    paid, skins = 0.0, 0
    now = _now().isoformat()
    for r in prev["rows"]:
        if not r["eligible"]:
            continue
        uid = r["user_id"]
        if r["prize_ton"] > 0:
            ton = r["prize_ton"]
            await db.users.update_one({"id": uid, "balance_ton": None}, {"$set": {"balance_ton": 0.0}})
            credited = (await db.users.update_one({"id": uid, "season_prizes": {"$ne": sid}},
                                                  {"$inc": {"balance_ton": ton, "total_income": ton},
                                                   "$addToSet": {"season_prizes": sid}})).modified_count
            if credited:                                 # the project pays it out of its real money
                await ledger.record(db, "season_prize", ton, user_id=uid, ref=f"{sid}:{uid}", note=s.get("name") or "")
            paid += ton                                  # credited now or by the payout this one resumes
            try:                                         # its history line, once (a resumed payout adds a missing one)
                await db.transactions.update_one({"id": f"season_prize:{sid}:{uid}"}, {"$setOnInsert": {
                    "id": f"season_prize:{sid}:{uid}", "tx_type": "season_prize", "type": "season_prize", "user_id": uid,
                    "amount": r["prize_ton"], "amount_ton": r["prize_ton"], "balance": "real", "season_id": sid,
                    "place": r["place"], "description": f"{s.get('name')}: {r['place']} место, +{_city(r['prize_ton'])} $CITY",
                    "status": "completed", "created_at": now, "completed_at": now}}, upsert=True)
            except Exception as e:  # noqa: BLE001 — the prize is credited; only its history line is missing
                logger.error(f"season prize history {sid}/{uid}: {e}")
        if r["skin_group"] and await skin_perks.grant(db, uid, r["skin_group"]):     # idempotent ($addToSet)
            skins += 1
        await db[POINTS].update_one({"season_id": sid, "user_id": uid},
                                    {"$set": {"prize": {"place": r["place"], "prize_ton": r["prize_ton"],
                                                        "skin_group": r["skin_group"], "at": now}}})
    report = {"pool_ton": prev["pool_ton"], "paid_ton": round(paid, 6), "skins_given": skins,
              "winners": sum(1 for r in prev["rows"] if r["eligible"]), "by": admin_id, "at": now}
    await db[SEASONS].update_one({"id": sid}, {"$set": {"status": "paid", "paid_at": now, "payout": report}})
    await _tell_winners(db, s, [r for r in prev["rows"] if r["eligible"]])
    return report


async def _tell_winners(db, s: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
    """A notification (in-app + Telegram) to every winner in his language: the place, the money, the skin."""
    try:
        from core.notify import notify_user_background
        from core.notif_i18n import render, label, user_lang
    except Exception as e:  # noqa: BLE001
        logger.warning(f"season notify: {e}")
        return
    groups = await _skin_groups(db, [r["skin_group"] for r in rows if r.get("skin_group")])
    for r in rows:
        try:
            u = await db.users.find_one({"id": r["user_id"]}, {"_id": 0, "id": 1, "language": 1})
            if not u:
                continue
            lang = user_lang(u)
            parts = []
            if r["prize_ton"] > 0:
                parts.append(label("season_money", lang).replace("{n}", _city(r["prize_ton"])))
            if r.get("skin_group"):
                name = (groups.get(r["skin_group"]) or {}).get("group_name") or r["skin_group"]
                parts.append(label("season_skin", lang).replace("{name}", html.escape(name, quote=False)))
            vars_ = {"place": r["place"], "reward_line": "; ".join(parts) or "—"}
            title, msg = render("season_prize", lang, **vars_)
            notify_user_background(db, u["id"], title=title, message=msg, type_key="season_prize", priority="info",
                                   i18n_key="season_prize", i18n_vars=vars_)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"season notify {r.get('user_id')}: {e}")


# ───────────────────────────── the player's view ─────────────────────────────
async def _skin_groups(db, keys: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    """The skin collections (only `keys`, when given), each with its best picture (skin_perks.preview_rank)."""
    import skin_perks
    q: Dict[str, Any] = {"is_standard": {"$ne": True}}
    if keys is not None:
        if not keys:
            return {}
        q["group_key"] = {"$in": keys}
    perks = await skin_perks.get_perks(db)
    out: Dict[str, Dict[str, Any]] = {}
    best: Dict[str, tuple] = {}
    async for x in db.business_skins.find(q, {"_id": 0, "group_key": 1, "group_name": 1, "image": 1, "level": 1,
                                              "business_type": 1}):
        k = x["group_key"]
        g = out.setdefault(k, {"group_key": k, "group_name": x.get("group_name") or k, "image": None,
                               "perk": perks.get(k)})
        rank = skin_perks.preview_rank(x)
        if x.get("image") and rank < best.get(k, (2, 2)):
            g["image"], best[k] = x["image"], rank
    return out


async def public_view(db, s: Dict[str, Any], uid: Optional[str]) -> Dict[str, Any]:
    pool = pool_ton(s)
    groups = await _skin_groups(db, [t["skin_group"] for t in s.get("rewards") or [] if t.get("skin_group")])
    rewards = []
    for t in s.get("rewards") or []:
        g = groups.get(t.get("skin_group") or "")
        rewards.append({**t, "share_ton": round(pool * t["pct_each"] / 100.0, 6),
                        "skin": ({"group_key": g["group_key"], "name": g["group_name"], "image": g["image"], "perk": g["perk"]}
                                 if g else None)})
    top = await _ranked(db, s["id"], max(10, min(last_place(s), 200)))
    me = None
    if uid:
        row = await db[POINTS].find_one({"season_id": s["id"], "user_id": uid}, {"_id": 0}) or {}
        pts = float(row.get("points") or 0)
        place = None
        if pts > 0 and not row.get("disq"):
            ahead = await db[POINTS].count_documents({        # the payout's order: points, then who got there first
                "season_id": s["id"], "disq": {"$ne": True},
                "$or": [{"points": {"$gt": pts}}, {"points": pts, "updated_at": {"$lt": row.get("updated_at") or ""}},
                        {"points": pts, "updated_at": row.get("updated_at"), "user_id": {"$lt": uid}}]})
            place = ahead + 1
        cut = await _points_at(db, s["id"], last_place(s))
        me = {"points": round(pts, 2), "place": place, "by_source": row.get("by_source") or {},
              "spent_real_ton": round(float(row.get("spent_real_ton") or 0), 6), "ref_friends": int(row.get("ref_friends") or 0),
              "prize": prize_for(s, place, row, pool) if place else None, "paid_prize": row.get("prize"),
              "to_prize_zone": (round(max(0.0, cut - pts) + 0.01, 2) if cut is not None and (place is None or place > last_place(s)) else 0.0),
              "disqualified": bool(row.get("disq"))}
    return {
        "season": {"id": s["id"], "name": s.get("name"), "theme": s.get("theme"), "phase": phase(s),
                   "starts_at": s["starts_at"], "ends_at": s["ends_at"], "pool_ton": pool, "pool_pct": s.get("pool_pct"),
                   "seed_ton": s.get("seed_ton") or 0,
                   "sources": [{"key": k, "rate": v["rate"], "dir": SOURCES[k]["dir"]}
                               for k, v in (s.get("sources") or {}).items() if k in SOURCES and v.get("on") and v.get("rate")],
                   "referral": s.get("referral") if (s.get("referral") or {}).get("on") else None,
                   "rewards": rewards, "min_points": s.get("min_points") or 0, "auto_payout": False, "manual_review": True,
                   "last_place": last_place(s)},
        "top": [{"place": r["place"], "name": r["name"], "points": round(float(r.get("points") or 0), 2), "me": r["user_id"] == uid}
                for r in top],
        "me": me, "server_now": _now().isoformat(),
    }


# ───────────────────────────── live pool ─────────────────────────────
async def run_pool_live(db, manager, tick: float = 2.0) -> None:
    """Every `tick` s, while somebody is connected to this process: the pool changed → one message to every socket."""
    last: Dict[str, float] = {}
    while True:
        try:
            await asyncio.sleep(tick)
            if not getattr(manager, "active_connections", None):
                continue
            s = await active_season(db, fresh=True) or None
            if not s:
                continue
            p = pool_ton(s)
            if last.get(s["id"]) != p:
                if s["id"] in last:
                    await manager.broadcast_here({"type": "season_pool", "season_id": s["id"], "pool_ton": p})
                last[s["id"]] = p
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            logger.warning(f"season pool live: {e}")


_live_task: Optional[asyncio.Task] = None
_finish_task: Optional[asyncio.Task] = None


async def finish_due(db, manager=None) -> List[Dict[str, Any]]:
    """Seasons whose end time has come: count the results and give the prizes (auto_payout), also a payout that was
    cut off mid-way. Several server processes may run this at once — pay() lets only one of them do it."""
    now = _now()
    stale = (now - timedelta(minutes=PAYING_STALE_MIN)).isoformat()
    due = await db[SEASONS].find({"$or": [{"status": "published", "ends_at": {"$lte": now.isoformat()}, "auto_payout": {"$ne": False}},
                                          {"status": "paying", "paying_at": {"$lt": stale}}]},
                                 {"_id": 0, "id": 1, "name": 1}).to_list(20)
    done = []
    for s in due:
        try:
            rep = await pay(db, s["id"], "auto")
            done.append({"id": s["id"], **rep})
            logger.info(f"season «{s.get('name')}» finished: {rep}")
            if manager is not None:
                await manager.broadcast({"type": "season_finished", "season_id": s["id"]})
        except HTTPException as e:
            if e.status_code != 409:                    # 409: another process is paying it right now
                logger.warning(f"season auto finish {s['id']}: {e.detail}")
        except Exception as e:  # noqa: BLE001 — the next round tries again (each prize is given once)
            logger.error(f"season auto finish {s['id']}: {e}")
    return done


async def _next_end_in(db) -> float:
    """Seconds until the nearest end of a season that finishes by itself (the loop wakes right then)."""
    s = await db[SEASONS].find_one({"status": "published", "auto_payout": {"$ne": False}}, {"_id": 0, "ends_at": 1},
                                   sort=[("ends_at", 1)])
    if not s:
        return FINISH_IDLE_S
    left = (to_aware(s["ends_at"]) - _now()).total_seconds()
    return left if left > 0 else FINISH_IDLE_S          # already past: finish_due just tried it (and failed)


async def run_auto_finish(db, manager=None) -> None:
    while True:
        try:
            await finish_due(db, manager)
            running = await active_season(db, fresh=True)
            if running:
                await season_market.rebuild(db, running)
            wait = await _next_end_in(db)
            await asyncio.sleep(min(FINISH_IDLE_S, wait + 0.05))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            logger.warning(f"season auto finish loop: {e}")
            await asyncio.sleep(5)


def start_pool_live(db, manager) -> None:
    global _live_task
    if _live_task and not _live_task.done():
        return
    _live_task = asyncio.get_running_loop().create_task(run_pool_live(db, manager))


def start_auto_finish(db, manager=None) -> None:
    global _finish_task
    if _finish_task and not _finish_task.done():
        return
    _finish_task = asyncio.get_running_loop().create_task(run_auto_finish(db, manager))


async def ensure_indexes(db) -> None:
    await db[SEASONS].create_index("id", unique=True)
    await db[SEASONS].create_index([("status", 1), ("starts_at", 1)])
    await db[POINTS].create_index([("season_id", 1), ("user_id", 1)], unique=True)
    await db[POINTS].create_index([("season_id", 1), ("points", -1)])
    await db[EVENTS].create_index("season_id")
    await db.transactions.create_index("season_trade.season_id", sparse=True)


# ───────────────────────────── API ─────────────────────────────
def _admin_row(s: Dict[str, Any]) -> Dict[str, Any]:
    return {**s, "phase": phase(s), "pool_ton": pool_ton(s)}


def create_season_router(db, get_current_user, get_current_admin, get_current_admin_2fa=None) -> APIRouter:
    """`get_current_admin_2fa` guards the payout (money): the admin's TOTP code when he has 2FA on."""
    init(db)
    root = APIRouter()
    r = APIRouter(prefix="/api/season", tags=["season"])
    a = APIRouter(prefix="/api/admin/seasons", tags=["season-admin"])

    @r.get("/brief")
    async def brief():
        """For the «Сезон» button: is there a season to show, and its pool (no login needed)."""
        s = await visible_season(db)
        if not s:
            return {"season": None}
        return {"season": {"id": s["id"], "theme": s.get("theme"), "phase": phase(s), "starts_at": s["starts_at"],
                           "ends_at": s["ends_at"], "pool_ton": pool_ton(s)}, "server_now": _now().isoformat()}

    @r.get("/current")
    async def current(user=Depends(get_current_user)):
        s = await visible_season(db)
        if not s:
            return {"season": None}
        return await public_view(db, s, getattr(user, "id", None))

    @r.get("/pool")
    async def pool():
        s = await visible_season(db)
        return {"season_id": s["id"], "pool_ton": pool_ton(s), "phase": phase(s)} if s else {"season_id": None}

    def _aid(admin) -> str:
        return str((admin.get("id") if isinstance(admin, dict) else getattr(admin, "id", "")) or "")

    async def _get(sid: str) -> Dict[str, Any]:
        s = await db[SEASONS].find_one({"id": sid}, {"_id": 0})
        if not s:
            raise HTTPException(status_code=404, detail="Сезон не найден")
        return s

    async def _no_clash(sid: str, s: Dict[str, Any]) -> None:
        """Two published seasons never overlap: the hooks count for one season at a time."""
        clash = await db[SEASONS].find_one({"id": {"$ne": sid}, "status": {"$in": ["published", "paying"]},
                                            "starts_at": {"$lt": s["ends_at"]}, "ends_at": {"$gt": s["starts_at"]}},
                                           {"_id": 0, "name": 1})
        if clash:
            raise HTTPException(status_code=400, detail=f"Даты пересекаются с сезоном «{clash.get('name')}»")

    @a.get("")
    async def list_seasons(admin=Depends(get_current_admin)):
        import skin_perks
        rows = await db[SEASONS].find({}, {"_id": 0}).sort("starts_at", -1).to_list(100)
        groups = await _skin_groups(db)
        return {"seasons": [_admin_row(s) for s in rows],
                "catalog": {"sources": [{"key": k, "ru": v["ru"], "dir": v["dir"]} for k, v in SOURCES.items()],
                            "perk_types": [{"key": k, "ru": v[1], "like": v[2]} for k, v in skin_perks.PERK_TYPES.items()],
                            "skin_groups": list(groups.values()), "themes": list(THEMES)},
                "template": new_year_template()}

    @a.post("")
    async def create(body: Dict[str, Any] = Body(default={}), admin=Depends(get_current_admin)):
        base = new_year_template()
        cfg = await clean_config(db, body or {}, base)
        s = {"id": str(uuid.uuid4()), **cfg, "status": "draft", "revenue_real_ton": 0.0,
             "created_at": _now().isoformat(), "updated_at": _now().isoformat(), "created_by": _aid(admin)}
        await db[SEASONS].insert_one(dict(s))
        return _admin_row(s)

    @a.put("/{sid}")
    async def update(sid: str, body: Dict[str, Any] = Body(...), admin=Depends(get_current_admin)):
        s = await _get(sid)
        if s.get("payout_snapshot") or s["status"] in ("paid", "paying", "cancelled"):
            raise HTTPException(status_code=400, detail="Этот сезон уже нельзя менять")
        cfg = await clean_config(db, body, {k: s.get(k, v) for k, v in new_year_template().items()})
        if phase(s) in ("active", "ended") and cfg["starts_at"] != s["starts_at"]:
            raise HTTPException(status_code=400, detail="Сезон уже начался: дату начала менять нельзя")
        if phase(s) == "ended" and cfg["ends_at"] != s["ends_at"]:
            raise HTTPException(status_code=400, detail="Сезон уже закончился: дату конца менять нельзя")
        if s["status"] == "published":
            await _no_clash(sid, cfg)
        await db[SEASONS].update_one({"id": sid}, {"$set": {**cfg, "updated_at": _now().isoformat()}})
        _forget_active()
        return _admin_row(await _get(sid))

    @a.post("/{sid}/publish")
    async def publish(sid: str, admin=Depends(get_current_admin)):
        s = await _get(sid)
        if s["status"] != "draft":
            raise HTTPException(status_code=400, detail="Опубликовать можно только черновик")
        return await _switch(sid, True)

    @a.post("/{sid}/unpublish")
    async def unpublish(sid: str, admin=Depends(get_current_admin)):
        return await _switch(sid, False)

    @a.post("/{sid}/toggle")
    async def toggle(sid: str, body: Dict[str, Any] = Body(...), admin=Depends(get_current_admin)):
        """«Сезон включён»: on — players see it and actions count; off — nothing counts, the page is hidden
        (the points already earned stay)."""
        return await _switch(sid, bool(body.get("on")))

    async def _switch(sid: str, on: bool) -> Dict[str, Any]:
        s = await _get(sid)
        if on:
            if s["status"] == "published":
                return _admin_row(s)
            if s["status"] != "draft":
                raise HTTPException(status_code=400, detail="Этот сезон уже нельзя включить")
            if to_aware(s["ends_at"]) <= _now():
                raise HTTPException(status_code=400, detail="Дата окончания уже прошла — поставьте новую и сохраните")
            await _no_clash(sid, s)
            now = _now().isoformat()
            upd: Dict[str, Any] = {"$set": {"status": "published", "published_at": now}, "$unset": {"switched_off_at": ""}}
            if s.get("switched_off_at"):                 # the time it was off: its charges stay out of the pool
                upd["$push"] = {"off_periods": {"from": s["switched_off_at"], "to": now}}
            await db[SEASONS].update_one({"id": sid, "status": "draft"}, upd)
        else:
            if s["status"] == "draft":
                return _admin_row(s)
            if phase(s) not in ("upcoming", "active"):
                raise HTTPException(status_code=400, detail="Сезон уже закончился — выключить его нельзя")
            await db[SEASONS].update_one({"id": sid, "status": "published"},
                                         {"$set": {"status": "draft", "switched_off_at": _now().isoformat()}})
        _forget_active()
        return _admin_row(await _get(sid))

    @a.post("/{sid}/cancel")
    async def cancel(sid: str, admin=Depends(get_current_admin)):
        s = await _get(sid)
        if s.get("payout_snapshot") or s["status"] in ("paid", "paying"):
            raise HTTPException(status_code=400, detail="Сезон уже выплачен")
        await db[SEASONS].update_one({"id": sid}, {"$set": {"status": "cancelled", "cancelled_at": _now().isoformat()}})
        _forget_active()
        return _admin_row(await _get(sid))

    @a.delete("/{sid}")
    async def delete(sid: str, admin=Depends(get_current_admin)):
        s = await _get(sid)
        if s["status"] != "draft":
            raise HTTPException(status_code=400, detail="Удалить можно только выключенный сезон")
        if await db[POINTS].count_documents({"season_id": sid, "points": {"$gt": 0}}, limit=1):
            raise HTTPException(status_code=400, detail="У сезона уже есть очки игроков — его можно только отменить")
        await db[SEASONS].delete_one({"id": sid})
        return {"ok": True}

    @a.get("/{sid}/standings")
    async def standings(sid: str, limit: int = 200, admin=Depends(get_current_admin)):
        s = await _get(sid)
        limit = max(1, min(int(limit), 1000))
        rows = await db[POINTS].find({"season_id": sid}, {"_id": 0}).sort([("points", -1), ("updated_at", 1), ("user_id", 1)]).limit(limit).to_list(limit)
        ids = [x["user_id"] for x in rows]
        names = {u["id"]: u.get("username") or "player"
                 async for u in db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "username": 1})} if ids else {}
        place = 0
        for x in rows:
            x["name"] = names.get(x["user_id"], "player")
            if not x.get("disq") and float(x.get("points") or 0) > 0:
                place += 1
                x["place"] = place
        players = await db[POINTS].count_documents({"season_id": sid, "points": {"$gt": 0}})
        return {"season": _admin_row(s), "rows": rows, "players": players}

    @a.post("/{sid}/disqualify")
    async def disqualify(sid: str, body: Dict[str, Any] = Body(...), admin=Depends(get_current_admin)):
        s = await _get(sid)
        if s.get("payout_snapshot") or s["status"] in ("paid", "paying"):
            raise HTTPException(status_code=400, detail="Сезон уже выплачен")
        uid = str(body.get("user_id") or "")
        res = await db[POINTS].update_one({"season_id": sid, "user_id": uid},
                                          {"$set": {"disq": bool(body.get("disq", True)), "disq_by": _aid(admin),
                                                    "disq_at": _now().isoformat()}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Игрока нет в таблице сезона")
        return {"ok": True}

    @a.post("/{sid}/recount-pool")
    async def recount_pool(sid: str, admin=Depends(get_current_admin)):
        s = await _get(sid)
        rev = await recount_revenue(db, s)
        return _admin_row({**s, "revenue_real_ton": rev})

    @a.get("/{sid}/payout-preview")
    async def preview(sid: str, admin=Depends(get_current_admin)):
        s = await _get(sid)
        return await final_preview(db, s) if phase(s) == "ended" else await payout_preview(db, s)

    @a.post("/{sid}/review")
    async def review(sid: str, body: Dict[str, Any] = Body(...), admin=Depends(get_current_admin_2fa or get_current_admin)):
        return await approve(db, sid, body.get("review_id"), _aid(admin))

    @a.post("/{sid}/payout")
    async def payout(sid: str, admin=Depends(get_current_admin_2fa or get_current_admin)):
        return await pay(db, sid, _aid(admin))

    root.include_router(r)
    root.include_router(a)
    return root
