"""Reconcile legacy tender collateral against the sum of open contract holds.

A reserve is a restriction on a user's real balance. Changing a reserve never
credits balance_ton. New holds are in integral microGRAMs, with the original
CITY field maintained for existing spend and withdrawal checks.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_CEILING
import logging

from fastapi import HTTPException

from core import wallet
from core.money import number

logger = logging.getLogger(__name__)
HOLDING_STATES = ["ACTIVE", "PENDING_FUNDS", "PENDING_RESOURCES", "PENDING_STORAGE"]
ACTIVE_TENDER_STATES = [*HOLDING_STATES, "PROPOSED"]
DEPOSIT = {"buyer": "buyer_escrow_deposit", "seller": "escrow_deposit"}
PROJECTION = {"id": 1, "buyer_id": 1, "seller_id": 1, "buyer_escrow_deposit": 1, "escrow_deposit": 1,
              "buyer_escrow_micro": 1, "seller_escrow_micro": 1, "amount_city": 1, "status": 1}


INCIDENT_KIND = "tender_reserve"


async def report_inconsistency(db, uid, reason, **details):
    """H1: a negative / unreadable reserve or a counter that disagrees with the contracts is a consistency incident,
    not spendable money. One open incident per (user, reason) in `reconciliation_incidents` (the admin «Сверка»),
    written outside the caller's transaction so it survives the rollback of the blocked operation.
    While the counter stays broken every real debit (core.balance.locked_real) and every tender transition
    (checked_reserve → 409) of the user is refused; heal_all / reconcile_all(repair=True) restore it."""
    from core import atomic
    raw = db.source if isinstance(db, atomic.Database) else db      # motor's db.source would be a collection
    try:
        await raw.reconciliation_incidents.update_one(
            {"_id": wallet.key("tender-incident", uid or "", reason)},
            {"$setOnInsert": {"kind": INCIDENT_KIND, "user_id": uid, "reason": reason, "status": "open",
                              "created_at": wallet.utc()},
             "$set": {"last_seen": wallet.utc(), "details": {k: v for k, v in details.items() if v is not None}},
             "$inc": {"seen": 1}},
            upsert=True)
    except Exception:
        logger.exception("Tender reserve incident could not be recorded for user_id=%s", uid)


def city_to_micro(value):
    """Round legacy fractional obligations up to a whole spendable unit."""
    return int((number(value if value is not None else 0) * 1000).to_integral_value(rounding=ROUND_CEILING))


def city(units):
    if not isinstance(units, int) or units < 0:
        raise ValueError("invalid_tender_reserve")
    amount = Decimal(units).scaleb(-3)
    if Decimal(str(float(amount))) != amount:
        raise ValueError("tender_legacy_precision")
    return float(amount)


def deposit(contract, role):
    key = DEPOSIT[role]
    units = contract.get(role + "_escrow_micro")
    if units is None:
        return city_to_micro(contract.get(key, contract.get("amount_city", 0)))
    if not isinstance(units, int) or isinstance(units, bool) or units < 0 or units != city_to_micro(contract.get(key)):
        raise ValueError("invalid_contract_reserve")
    return int(units)


async def actual_reserved(db, uid, session=None):
    query = {"status": {"$in": HOLDING_STATES}, "$or": [{"seller_id": uid}, {"buyer_id": uid}]}
    total = 0
    async for contract in db.tender_contracts.find(query, PROJECTION, session=session):
        for role in DEPOSIT:
            if contract.get(role + "_id") == uid:
                total += deposit(contract, role)
    return total


async def actual_frozen_city(db, user_id: str) -> float:
    return city(await actual_reserved(db, user_id))


def verified_counter(user):
    units = city_to_micro(user.get("frozen_city_for_tenders"))
    if user.get("tender_reserved_micro", units) != units:
        raise ValueError("inconsistent_tender_reserve")
    return units


async def checked_reserve(db, user, session):
    """Never consume another contract's reserve to cover an inconsistent one."""
    try:
        stored = verified_counter(user)
        total = await actual_reserved(db, user["id"], session)
        if total != stored:
            raise ValueError("tender_counter_drift")
    except ValueError as exc:
        logger.error("Tender reserve mismatch for user_id=%s", user["id"])
        await report_inconsistency(db, user["id"], str(exc) or "tender_reserve_mismatch",
                                   frozen_city=user.get("frozen_city_for_tenders"),
                                   reserved_micro=user.get("tender_reserved_micro"))
        raise HTTPException(409, "tender_escrow_inconsistent") from exc
    return stored


async def _reconcile(db, uid, *, repair):
    async def check(session):
        user = await db.users.find_one(
            {"id": uid}, {"id": 1, "balance_ton": 1, "frozen_city_for_tenders": 1, "tender_reserved_micro": 1},
            session=session)
        if not user:
            return {"status": "missing", "user_id": uid}
        counter = user.get("frozen_city_for_tenders")
        try:
            expected = await actual_reserved(db, uid, session)
            expected_city = city(expected)
            covered = number(user.get("balance_ton", 0)) * 1_000_000 >= expected
        except ValueError:
            logger.error("Invalid tender collateral for user_id=%s", uid)
            await report_inconsistency(db, uid, "invalid_contract")
            return {"status": "invalid_contract", "user_id": uid}
        try:
            same = verified_counter(user) == expected and number(counter or 0) == number(expected_city)
        except ValueError:
            same = False
            await report_inconsistency(db, uid, "invalid_counter", frozen_city=counter,
                                       reserved_micro=user.get("tender_reserved_micro"), expected_micro=expected)
        info = {"user_id": uid, "expected_micro": expected, "covered": covered}
        if same and covered:
            return {"status": "ok", **info}
        status = "drift" if covered else "underfunded"
        logger.warning("Tender escrow %s for user_id=%s", status, uid)
        if repair:
            if not same:
                changed = await db.users.update_one(
                    {"_id": user["_id"], "frozen_city_for_tenders": counter,
                     "tender_reserved_micro": user.get("tender_reserved_micro")},
                    {"$set": {"tender_reserved_micro": expected, "frozen_city_for_tenders": expected_city},
                     "$inc": {"tender_reserve_version": 1}}, session=session)
                if not changed.matched_count:
                    raise HTTPException(409, "tender_reconcile_conflict")
                status = "repaired" if covered else "underfunded"
            # One exception per incident, audited even when repair is possible.
            await db.tender_escrow_alerts.update_one(
                {"_id": wallet.key("tender-alert", uid, str(counter), expected, status)},
                {"$setOnInsert": {**info, "old_city": counter, "status": status, "created_at": wallet.utc()},
                 "$set": {"last_seen": wallet.utc()}}, upsert=True, session=session)
        return {"status": status, **info}

    return await wallet.transact(db, check)


async def effective_frozen_city(db, user) -> float:
    """Return a live hold and reconcile stale positives, zeroes and negatives."""
    user = user or {}
    uid = user.get("id")
    try:
        stored = city(verified_counter(user))
    except ValueError:
        logger.error("Invalid frozen tender amount for user_id=%s", uid)
        await report_inconsistency(db, uid, "invalid_counter", frozen_city=user.get("frozen_city_for_tenders"))
        stored = None
    if not uid:
        return stored or 0.0
    try:
        expected = await actual_frozen_city(db, uid)
        if stored == expected:
            return expected
        result = await _reconcile(db, uid, repair=True)
        if result["status"] in ("ok", "repaired", "underfunded"):
            return city(result["expected_micro"])
    except Exception:
        logger.warning("Tender escrow verification unavailable for user_id=%s", uid, exc_info=True)
    # A missing or unreadable reserve cannot increase displayed availability.
    try:
        return max(stored or 0.0, float(number(user.get("balance_ton", 0)) * 1000))
    except ValueError:
        return stored or 0.0


async def reconcile_all(db, *, repair=False):
    """Include active contracts with absent or zero counters and orphan counters."""
    counts = {"ok": 0, "drift": 0, "repaired": 0, "missing": 0, "underfunded": 0, "invalid_contract": 0}
    ids = set()
    async for u in db.users.find({"$or": [
            {"frozen_city_for_tenders": {"$nin": [None, 0]}},
            {"tender_reserved_micro": {"$nin": [None, 0]}}]}, {"id": 1, "_id": 0}):
        if u.get("id"):
            ids.add(u["id"])
    query = {"status": {"$in": HOLDING_STATES}}
    async for c in db.tender_contracts.find(query, {"seller_id": 1, "buyer_id": 1, "_id": 0}):
        ids.update(c[k] for k in ("seller_id", "buyer_id") if c.get(k))
    for uid in ids:
        result = await _reconcile(db, uid, repair=repair)
        counts[result["status"]] += 1
        if result["status"] in ("invalid_contract", "missing") and repair:
            await db.tender_escrow_alerts.update_one(
                {"_id": wallet.key("tender-alert", uid, result["status"])},
                {"$set": {**result, "last_seen": wallet.utc()}}, upsert=True)
    return counts


async def heal_all(db) -> int:
    """Existing startup hook. Repairs counters only, never creates funds."""
    for role in ("seller_id", "buyer_id"):
        await db.tender_contracts.create_index([(role, 1), ("status", 1)])
    report = await reconcile_all(db, repair=True)
    if any(report[k] for k in ("missing", "underfunded", "invalid_contract")):
        logger.error("Tender reserves require review: %s", report)
    return report["repaired"]
