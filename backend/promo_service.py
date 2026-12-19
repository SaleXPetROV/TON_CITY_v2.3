"""
Promo / Referral Rally service.

Handles:
- MSK date/time helpers (fixed +03:00 offset per spec)
- Active campaign lookup & CRUD helpers
- Aggregate leaderboard (referrals by total or active count)
- 1.5 TON activation bonus payment hook (only while campaign is active)
- Campaign freeze (winners snapshot)

Everything is designed to work with the existing Motor MongoDB driver
attached to `core.database.db`.
"""
from __future__ import annotations

import logging
import uuid
import time
from datetime import datetime, timezone, timedelta, date
from typing import Optional, List, Dict, Any, Tuple

logger = logging.getLogger(__name__)

# MSK is UTC+3, fixed year-round (Russia has no DST).
MSK_TZ = timezone(timedelta(hours=3))

CAMPAIGN_TYPE = "referral_rally"
COLLECTION = "promo_campaigns"

# In-process cache for leaderboard results.
# Key: (campaign_id, sort, offset, limit) -> {"ts": epoch, "data": {...}}
_leaderboard_cache: dict = {}
_LEADERBOARD_TTL = 60.0  # seconds — per spec, refresh every minute


# ==================== TIME HELPERS ====================

def now_msk() -> datetime:
    """Current time in MSK timezone (UTC+3)."""
    return datetime.now(MSK_TZ)


def to_msk(dt) -> datetime:
    """Coerce a datetime or ISO-string to an aware MSK datetime."""
    if isinstance(dt, str):
        # Handle Z suffix
        s = dt.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return now_msk()
    if dt.tzinfo is None:
        # Assume UTC if naive
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(MSK_TZ)


def msk_today_str() -> str:
    """Current date in MSK as YYYY-MM-DD (used for daily modal cooldown)."""
    return now_msk().date().isoformat()


# ==================== PRESALE SORT SWITCH ====================
# Before the presale the referral leaderboard (and the promo announcement /
# top-3) is ordered by TOTAL invited referrals ("по количеству"). From the
# presale onward — until the campaign ends — it is ordered by ACTIVE referrals.
PRESALE_MSK = datetime(2026, 7, 21, 15, 0, 0, tzinfo=MSK_TZ)


def is_before_presale() -> bool:
    """True while we are still before the presale moment (MSK)."""
    return now_msk() < PRESALE_MSK


def current_leaderboard_sort() -> str:
    """Sort mode for the referral leaderboard and every campaign broadcast:
    always ranks users by the number of ACTIVE referrals they brought in
    (i.e. referred users with a mature paid purchase). Invitees who
    haven't activated yet do not count towards the rank — only real,
    game-participating referrals do. The presale flip-flop that used to
    switch this to `total` before 21 Jul 2026 has been removed per product
    request: the announcement must always reflect the number of active
    referrals so the placings and the "no active referrals yet" message
    stay consistent."""
    return "active"


# ==================== CAMPAIGN HELPERS ====================

async def get_active_campaign(db) -> Optional[Dict[str, Any]]:
    """Return the active referral_rally campaign or None."""
    doc = await db[COLLECTION].find_one(
        {"type": CAMPAIGN_TYPE, "status": "active"},
        {"_id": 0},
    )
    return doc


async def get_recent_finished_campaign(db, days: int = 7) -> Optional[Dict[str, Any]]:
    """Return the most recent finished campaign whose frozen_at is within `days`."""
    cutoff = now_msk() - timedelta(days=days)
    docs = await db[COLLECTION].find(
        {"type": CAMPAIGN_TYPE, "status": "finished"},
        {"_id": 0},
    ).sort("frozen_at", -1).limit(1).to_list(1)
    if not docs:
        return None
    doc = docs[0]
    frozen_at = doc.get("frozen_at")
    if not frozen_at:
        return None
    try:
        fa = to_msk(frozen_at)
        if fa >= cutoff:
            return doc
    except Exception:
        return None
    return None


async def get_campaign_history(db, limit: int = 50) -> List[Dict[str, Any]]:
    """All campaigns, most recent first (for admin history tab)."""
    docs = await db[COLLECTION].find(
        {"type": CAMPAIGN_TYPE},
        {"_id": 0},
    ).sort("created_at", -1).limit(limit).to_list(limit)
    return docs


async def create_campaign(
    db,
    admin_id: str,
    ends_at_iso_msk: str,
    prizes_ton: List[float],
    per_active_ton: float = 1.5,
    min_real_ton: float = 1.5,
    hold_days: int = 7,
) -> Dict[str, Any]:
    """Create a new active campaign. Only one can be active at a time."""
    existing = await get_active_campaign(db)
    if existing:
        raise ValueError("Активная акция уже существует")

    # Coerce ends_at to MSK (input may be ISO with/without tz)
    ends_at_msk = to_msk(ends_at_iso_msk)
    now = now_msk()
    if ends_at_msk <= now:
        raise ValueError("Дата окончания должна быть в будущем")

    from core.money import micros
    if not 7 <= hold_days <= 14 or not micros(min_real_ton) or micros(min_real_ton) < micros(per_active_ton):
        raise ValueError("Ожидание 7–14 дней. Порог должен быть положительным и не ниже суммы бонуса.")
    # Normalise prizes to a list of 3 floats (top-3).
    prz = list(prizes_ton) if prizes_ton else [100.0, 50.0, 20.0]
    while len(prz) < 3:
        prz.append(0.0)
    prz = [float(p) for p in prz[:3]]

    campaign = {
        "id": str(uuid.uuid4()),
        "type": CAMPAIGN_TYPE,
        "status": "active",
        "starts_at": now.isoformat(),
        "ends_at": ends_at_msk.isoformat(),
        "frozen_at": None,
        "config": {
            "prizes_ton": prz,
            "per_active_ton": float(per_active_ton),
            "min_real_ton": min_real_ton, "hold_days": hold_days,
        },
        "winners": [],
        "created_by": admin_id,
        "created_at": now.isoformat(),
    }
    await db[COLLECTION].insert_one(dict(campaign))
    # New campaign starts — force everyone to see the modal at least once today
    try:
        await db.users.update_many({}, {"$unset": {"promo_last_seen_date_msk": ""}})
    except Exception as _e:
        logger.warning(f"reset promo_last_seen_date_msk failed: {_e}")
    _invalidate_leaderboard_cache()
    logger.info(f"📢 Referral rally created (id={campaign['id']}, ends_at={ends_at_msk.isoformat()})")
    return campaign


async def cancel_campaign(db, campaign_id: str, admin_id: str) -> bool:
    """Cancel an active campaign without picking winners."""
    now = now_msk()
    res = await db[COLLECTION].update_one(
        {"id": campaign_id, "status": "active"},
        {"$set": {
            "status": "cancelled",
            "frozen_at": None,
            "cancelled_at": now.isoformat(),
            "cancelled_by": admin_id,
        }},
    )
    _invalidate_leaderboard_cache()
    return res.modified_count > 0


# ==================== LEADERBOARD AGGREGATE ====================

REF_FIELDS = ("referrerId", "partner_ref_id", "ref_by", "referrer_id", "invited_by")   # who invited a user
_indexed: set = set()                 # databases whose leaderboard indexes are ensured in this process


async def ensure_indexes(db) -> None:
    """Indexes of the referral leaderboard (ТЗ H15): each «who invited» field, users.id for the referrer's card,
    qualified_referrals by referrer. Created once per process and database; errors are only logged."""
    key = getattr(db, "name", None) or id(db)
    if key in _indexed:
        return
    specs = [("users", [(f, 1)], {"sparse": True}) for f in REF_FIELDS] + [
        ("users", [("id", 1)], {}),
        ("users", [("b2b_is_partner", 1)], {"sparse": True}),
        ("qualified_referrals", [("referrer_id", 1), ("campaign_id", 1), ("user_id", 1)], {}),
    ]
    for coll, keys, opts in specs:
        try:
            await getattr(db, coll).create_index(keys, **opts)
        except Exception as e:  # an existing index with other options (users.id unique) is fine
            logger.debug(f"leaderboard index {coll} {keys}: {e}")
    _indexed.add(key)


def _qualified_condition(campaign_id, include_partners) -> Dict[str, Any]:
    condition: Dict[str, Any] = {"type": "qualified_referral"}
    if campaign_id and campaign_id != "_global_":
        condition["campaign_id"] = campaign_id
    if not include_partners:
        condition["partner"] = False
    return condition


def _order(sort) -> Dict[str, int]:
    return {"total": -1, "active": -1, "id": 1} if sort == "total" else {"active": -1, "total": -1, "id": 1}


def _ranking(sort, campaign_id, include_partners=False):
    """Referrers with at least one invited / qualified friend, ranked — O(referred users), not O(users²) (ТЗ H15).

    Invited users are found through the indexed «who invited» fields and grouped by the inviter ($group), the
    qualified friends come grouped from qualified_referrals (a repeated event of the same friend counts once),
    the inviter's own card is one indexed lookup by users.id. Users without any referral are not in this
    pipeline: compute_referrals_leaderboard lists them after the referrers (total = active = 0, by id)."""
    refs = [{"$ifNull": ["$" + f, None]} for f in REF_FIELDS]
    return [
        {"$match": {"$or": [{f: {"$type": "string"}} for f in REF_FIELDS]}},
        {"$project": {"_id": 0, "refs": {"$setDifference": [refs, [None, ""]]}}},
        {"$unwind": "$refs"},
        {"$group": {"_id": "$refs", "total": {"$sum": 1}}},
        {"$unionWith": {"coll": "qualified_referrals", "pipeline": [
            {"$match": _qualified_condition(campaign_id, include_partners)},
            {"$group": {"_id": {"r": "$referrer_id", "u": "$user_id"}}},
            {"$group": {"_id": "$_id.r", "active": {"$sum": 1}}}]}},
        {"$group": {"_id": "$_id", "total": {"$sum": {"$ifNull": ["$total", 0]}},
                    "active": {"$sum": {"$ifNull": ["$active", 0]}}}},
        {"$lookup": {"from": "users", "localField": "_id", "foreignField": "id", "as": "_u",
                     "pipeline": [{"$project": {"_id": 0, "id": 1, "b2b_is_partner": 1}}, {"$limit": 1}]}},
        {"$unwind": "$_u"},
        {"$match": {} if include_partners else {"_u.b2b_is_partner": {"$ne": True}}},
        {"$project": {"_id": 0, "id": "$_id", "total": 1, "active": 1}},
        {"$sort": _order(sort)},
    ]


_CARD = {"_id": 0, "id": 1, "username": 1, "avatar": 1, "created_at": 1, "wallet_address": 1}


async def _user_count(db, include_partners: bool) -> int:
    if include_partners:
        return await db.users.estimated_document_count()
    return max(0, await db.users.estimated_document_count() - await db.users.count_documents({"b2b_is_partner": True}))


async def compute_referrals_leaderboard(
    db,
    sort: str = "active",
    offset: int = 0,
    limit: int = 100,
    include_partners: bool = False,
    campaign_id=None,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Referral leaderboard over ALL registered users: the referrers first (ranked), then the users with no
    referrals (total=0, active=0) by id.
    sort: 'active' (default) or 'total'.
    include_partners: when True, B2B partner referrers are INCLUDED (used by the
      admin "Данные → Рефералы" data section — a partner is still a project user
      and their referrals must be counted). When False (default, referral rally
      competition) partners are excluded.
    Returns (rows, total_users_count).
    """
    if not campaign_id and not include_partners:
        campaign_id = (await get_active_campaign(db) or {}).get("id")
    await ensure_indexes(db)
    offset, limit = int(max(0, offset)), int(max(1, min(limit, 500)))
    pipeline = _ranking(sort, campaign_id, include_partners)
    got = await db.users.aggregate(pipeline + [{"$facet": {
        "page": [{"$skip": offset}, {"$limit": limit}], "n": [{"$count": "n"}]}}], allowDiskUse=True).to_list(1)
    page = got[0]["page"] if got else []
    n_ranked = (got[0]["n"][0]["n"] if got and got[0]["n"] else 0)
    cards = {u["id"]: u async for u in db.users.find({"id": {"$in": [r["id"] for r in page]}}, _CARD)} if page else {}
    rows = [{**{k: v for k, v in cards.get(r["id"], {}).items() if k != "id"}, "user_id": r["id"],
             "total": r["total"], "active": r["active"]} for r in page]
    if len(rows) < limit:                     # the rest of the page: users without referrals, by id
        skip = max(0, offset - n_ranked)
        seen = {r["id"] async for r in db.users.aggregate(pipeline[:-1] + [{"$project": {"id": 1}}], allowDiskUse=True)}
        base = {} if include_partners else {"b2b_is_partner": {"$ne": True}}
        async for u in db.users.find(base, _CARD).sort("id", 1):
            if u.get("id") in seen:
                continue
            if skip:
                skip -= 1
                continue
            rows.append({**{k: v for k, v in u.items() if k != "id"}, "user_id": u.get("id"), "total": 0, "active": 0})
            if len(rows) >= limit:
                break
    for i, r in enumerate(rows):
        r["rank"] = offset + i + 1
    return rows, await _user_count(db, include_partners)


async def get_leaderboard_cached(
    db,
    sort: str = "active",
    offset: int = 0,
    limit: int = 100,
    campaign_id: str = "_global_",
) -> Tuple[List[Dict[str, Any]], int]:
    """Cached leaderboard (per-process, TTL=60s)."""
    key = (campaign_id, sort, int(offset), int(limit))
    entry = _leaderboard_cache.get(key)
    now = time.time()
    if entry and (now - entry["ts"] < _LEADERBOARD_TTL):
        return entry["rows"], entry["total"]

    rows, total = await compute_referrals_leaderboard(db, sort=sort, offset=offset, limit=limit, campaign_id=campaign_id)
    _leaderboard_cache[key] = {"ts": now, "rows": rows, "total": total}
    return rows, total


def _invalidate_leaderboard_cache():
    _leaderboard_cache.clear()


# Public alias for callers outside this module (e.g. b2b_partners).
def invalidate_leaderboard_cache():
    _invalidate_leaderboard_cache()


async def compute_user_referral_stats(db, user_id: str, sort: str = "active", campaign_id=None) -> Dict[str, Any]:
    if not campaign_id:
        campaign_id = (await get_active_campaign(db) or {}).get("id")
    await ensure_indexes(db)
    me = await db.users.find_one({"id": user_id}, {"_id": 0, "id": 1, "b2b_is_partner": 1})
    if not me or me.get("b2b_is_partner") is True:
        return {"rank": None, "active": 0, "total": 0}
    pipeline = _ranking(sort, campaign_id)
    pipeline.pop()                                            # no sort: only my row and the rows ahead of me
    mine = await db.users.aggregate(pipeline + [{"$match": {"id": user_id}}]).to_list(1)
    if not mine:                                              # no referrals: after every referrer, by id
        referrers = await db.users.aggregate(pipeline + [{"$count": "n"}]).to_list(1)
        before = await db.users.aggregate(pipeline + [{"$match": {"id": {"$lt": user_id}}}, {"$count": "n"}]).to_list(1)
        plain_before = await db.users.count_documents({"id": {"$lt": user_id}, "b2b_is_partner": {"$ne": True}}) \
            - ((before[0]["n"]) if before else 0)
        return {"rank": ((referrers[0]["n"]) if referrers else 0) + plain_before + 1, "active": 0, "total": 0}
    m = mine[0]
    k1, k2 = ("total", "active") if sort == "total" else ("active", "total")
    ahead = {"$or": [{k1: {"$gt": m[k1]}}, {k1: m[k1], k2: {"$gt": m[k2]}}, {k1: m[k1], k2: m[k2], "id": {"$lt": user_id}}]}
    n = await db.users.aggregate(pipeline + [{"$match": ahead}, {"$count": "n"}]).to_list(1)
    return {"rank": ((n[0]["n"]) if n else 0) + 1, "active": m["active"], "total": m["total"]}


async def pending_holds(db, campaign):
    return bool(await db.transactions.find_one({"$or": [
        {"qualification_state": "hold", "qualification_campaign": campaign["id"]},
        {"qualification_state": "new", "created_at": {
            "$gte": to_msk(campaign["starts_at"]).astimezone(timezone.utc).isoformat(),
            "$lt": to_msk(campaign["ends_at"]).astimezone(timezone.utc).isoformat()}},
    ]}, {"_id": 1}))


async def freeze_campaign(db, campaign: Dict[str, Any]) -> Dict[str, Any]:
    """
    Take a snapshot of the top-3, persist as `winners`, mark campaign finished.
    Idempotent: returns existing winners if already finished.
    """
    if campaign.get("status") == "finished" and campaign.get("winners"):
        return campaign

    if await pending_holds(db, campaign):
        from fastapi import HTTPException
        raise HTTPException(409, "Не завершена проверка покупок рефералов")
    top_rows, _ = await compute_referrals_leaderboard(db, sort="active", offset=0, limit=3,
                                                     campaign_id=campaign["id"])
    prizes = campaign.get("config", {}).get("prizes_ton", [100.0, 50.0, 20.0])
    winners: List[Dict[str, Any]] = []
    for i, r in enumerate(top_rows[:3]):
        if r["active"] < 1:
            continue
        winners.append({
            "rank": i + 1,
            "user_id": r.get("user_id"),
            "username": r.get("username") or "",
            "active_count": r.get("active", 0),
            "total_count": r.get("total", 0),
            "prize_ton": float(prizes[i]) if i < len(prizes) else 0.0,
            "paid": False,
        })

    now = now_msk()
    res = await db[COLLECTION].update_one(
        {"id": campaign["id"], "status": "active"},
        {"$set": {
            "status": "finished",
            "frozen_at": now.isoformat(),
            "winners": winners,
        }},
    )
    _invalidate_leaderboard_cache()
    if res.modified_count == 0:
        # Someone else finished it — reload
        doc = await db[COLLECTION].find_one({"id": campaign["id"]}, {"_id": 0})
        return doc or campaign

    fresh = await db[COLLECTION].find_one({"id": campaign["id"]}, {"_id": 0})
    logger.info(f"🏁 Campaign {campaign['id']} frozen with {len(winners)} winners")
    return fresh or campaign
