"""One user document owns the whole tutorial, including its one-shot T3 receipt."""
from datetime import datetime, timezone

from fastapi import HTTPException

VERSION = 3
REWARD_ID = "starter_t3"
GRANT_FIELD = f"tutorial_grants.v{VERSION}.{REWARD_ID}"
T3_REWARD_RESOURCES = frozenset({
    "neuro_core", "gold_bill", "license_token", "luck_chip",
    "war_protocol", "bio_module", "gateway_code",
})


def now():
    return datetime.now(timezone.utc).isoformat()


def claimed(user):
    grants = (user.get("tutorial_grants") or {}).get(f"v{VERSION}") or {}
    return bool(user.get("tutorial_t3_reward_granted") or REWARD_ID in grants)


def status_of(user):
    """Recognize pre-v3 users even when an old /reset cleared the completion flag."""
    if user.get("tutorial_completed") or user.get("tutorial_status") == "completed":
        return "completed"
    if user.get("tutorial_active") or user.get("tutorial_status") == "in_progress":
        return "in_progress"
    if user.get("tutorial_skipped") or claimed(user) or user.get("tutorial_session_id"):
        return "completed"
    return "not_started"


def account(user):
    return {"_id": user["_id"]} if "_id" in user else {"id": user["id"]}


def revision(user):
    """Only tutorial fields participate in CAS. Concurrent deposits/production are independent."""
    return {
        **account(user),
        **{key: user.get(key) for key in (
            "tutorial_status", "tutorial_active", "tutorial_completed", "tutorial_skipped",
            "tutorial_session_id", "tutorial_current_step", "tutorial_reward_pending",
            "tutorial_t3_reward_granted",
        )},
    }


def isolated(user):
    return user.get("tutorial_version") == VERSION and bool(user.get("tutorial_session_id"))


def legacy_state(user):
    return not isolated(user) and bool(
        user.get("tutorial_active") or user.get("tutorial_state")
        or user.get("tutorial_snapshot") or user.get("tutorial_bonus_ton")
    )


async def cleanup_legacy(db, user):
    """Old tours mixed grants with player stock. Never debit a player based on a guess.

    Keep only provenance for the affected keys. Remove exactly the legacy shadow
    objects owned by this player, with the tutorial flag, before unlocking the account.
    """
    uid = user["id"]
    state = user.get("tutorial_state") or {}
    grants = state.get("granted_resources") or state.get("fake_resources") or {}
    bonus = user.get("tutorial_bonus_ton") or 0
    review = None
    if grants or bonus:
        review = {"pending": True, "recorded_at": now(), "granted_resources": grants,
                  "tutorial_bonus_ton": bonus, "fake_lot_id": state.get("fake_lot_id")}
        if state.get("fake_lot_id"):
            lot = await db.market_listings.find_one(
                {"seller_id": uid, "tutorial": True, "id": state["fake_lot_id"]},
                {"_id": 0, "resource_type": 1, "amount": 1, "status": 1},
            )
            if lot:
                review["listed"] = lot
    await db.market_listings.delete_many({
        "tutorial": True, "$or": [{"seller_id": uid}, {"tutorial_seed_for": uid}],
    })
    await db.businesses.delete_many({"owner": uid, "tutorial": True})
    # Never match null wallet addresses belonging to unrelated players.
    await db.transactions.delete_many({"user_id": uid, "tutorial": True})
    return review


async def complete(db, user, *, choice=None, reason="finish"):
    """Settle a session or the welcome picker's two-stage skip using one conditional write.

    New practice items never reach users.resources. Dropping the current batch
    discards only the unspent units. A real gift uses a separate, unsellable slot.
    """
    if choice is not None and choice not in T3_REWARD_RESOURCES:
        raise HTTPException(400, "tutorial_invalid_reward")
    for _ in range(4):
        status = status_of(user)
        already = claimed(user)
        pending = status == "completed" and user.get("tutorial_reward_pending")
        legacy = legacy_state(user)
        can_settle = status == "in_progress" and reason != "skip"
        if reason == "skip":
            can_settle = status == "not_started" or (pending and choice and not already)
        if not can_settle and not (legacy and reason == "legacy"):
            return {"ok": True, "changed": False, "already_completed": status == "completed",
                    "already_active": status == "in_progress", "t3_reward": None,
                    "t3_already_claimed": already}

        stamp = now()
        fields = {
            "tutorial_status": "completed", "tutorial_active": False, "tutorial_completed": True,
            "tutorial_completed_at": user.get("tutorial_completed_at") or stamp,
            "tutorial_reward_pending": bool(reason in ("skip", "abandon") and not choice and not already),
        }
        if reason in ("skip", "abandon", "reset"):
            fields.update(tutorial_skipped=True, tutorial_skipped_at=user.get("tutorial_skipped_at") or stamp)
        if legacy:
            review = await cleanup_legacy(db, user)
            if review:
                fields["tutorial_legacy_review"] = review

        query = revision(user)
        update = {"$set": fields, "$unset": {
            "tutorial_snapshot": "", "tutorial_state": "", "tutorial_current_step": "",
            "tutorial_started_at": "", "tutorial_bonus_ton": "",
        }}
        grant = choice if can_settle and not already else None
        if grant:
            # One immutable key per (user_id, tutorial_version, reward_id). The
            # shared flag also serializes this claim against guide.py and quests.py.
            query[GRANT_FIELD] = {"$exists": False}
            fields.update({
                GRANT_FIELD: {"user_id": user["id"], "tutorial_version": VERSION, "reward_id": REWARD_ID,
                              "resource": grant, "amount": 1, "granted_at": stamp},
                "tutorial_t3_reward_granted": True, "tutorial_t3_reward_choice": grant,
                "tutorial_t3_reward_granted_at": stamp, "t3_reward_restored": True,
            })
            update["$inc"] = {f"resources.{grant}_tutorial": 1, "booster_rev": 1}
        result = await db.users.update_one(query, update)
        if result.modified_count:
            if grant:
                from boosters import fit_starter_gift
                await fit_starter_gift(db, user["id"], grant)
            return {"ok": True, "changed": True, "t3_reward": grant, "t3_already_claimed": already}

        # Another step, completion, or onboarding claimant won. Re-check eligibility.
        fresh = await db.users.find_one(account(user))
        if not fresh or fresh.get("tutorial_session_id") != user.get("tutorial_session_id"):
            raise HTTPException(409, "tutorial_session_changed")
        user = fresh
    raise HTTPException(409, "tutorial_state_changed")
