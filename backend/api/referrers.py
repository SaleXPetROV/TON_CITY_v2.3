"""Who invited a player."""
from typing import Optional

from api.base import _trade_db, db, logger


async def _resolve_user_referrer(user_doc: dict) -> Optional[str]:
    """The referrer id of a player: `referrerId`, or — for accounts where only `ref_by` / `partner_ref_id` /
    start_param was recorded — the first of those that is an existing other player."""
    db = _trade_db()
    if not user_doc:
        return None
    rid = user_doc.get("referrerId")
    if rid:
        return str(rid)
    try:
        from routes.partner_programs import user_referrer_ids
        cands = [c for c in user_referrer_ids(user_doc) if c and c != user_doc.get("id")]
    except Exception:
        cands = []
    for c in cands:
        c = c[4:] if c.startswith("ref_") else c
        if await db.users.find_one({"id": c}, {"_id": 0, "id": 1}):
            return c
    return None


async def repair_referrer_ids() -> int:
    """One-time repair (idempotent, runs at startup): players attributed to a referrer only through `ref_by` /
    `partner_ref_id` / start_param got no `referrerId` — they were listed in the referrer's list but the 5 %
    referral income was never paid for their sales. Sets `referrerId` (and `partner_ref_id` when empty)."""
    fixed = 0
    q = {"$and": [{"$or": [{"referrerId": {"$exists": False}}, {"referrerId": None}, {"referrerId": ""}]},
                  {"$or": [{"ref_by": {"$nin": [None, ""]}}, {"partner_ref_id": {"$nin": [None, ""]}},
                           {"start_param": {"$nin": [None, ""]}}, {"referrer_id": {"$nin": [None, ""]}},
                           {"invited_by": {"$nin": [None, ""]}}]}]}
    async for u in db.users.find(q, {"_id": 0, "id": 1, "ref_by": 1, "partner_ref_id": 1, "start_param": 1,
                                     "startParam": 1, "referrer_id": 1, "invited_by": 1, "referrer": 1}):
        if not u.get("id"):
            continue
        rid = await _resolve_user_referrer(u)
        if not rid or rid == u["id"]:
            continue
        upd = {"referrerId": rid}
        if not u.get("partner_ref_id"):
            upd["partner_ref_id"] = rid
        r = await db.users.update_one({"id": u["id"], "$or": [{"referrerId": {"$exists": False}}, {"referrerId": None},
                                                              {"referrerId": ""}]}, {"$set": upd})
        fixed += r.modified_count
    if fixed:
        logger.info(f"referrals: repaired referrerId on {fixed} account(s)")
    return fixed
