"""Transactional payment commands. All business callbacks must be safe to retry.

Internal accounts hold integral microGRAMs. Existing user columns remain the
only spendable user balance until all legacy writers have been migrated.
No callbacks, network sends or notifications run outside MongoDB on a retry.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from datetime import datetime, timezone
from decimal import Decimal
from inspect import isawaitable

from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import ConfigurationError, DuplicateKeyError, OperationFailure, PyMongoError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from core.money import credit, debit, grams, micros, number

_FIELDS = {"real": "balance_ton", "bonus": "bonus_balance"}
_INTERNAL = {"pool", "escrow", "fees", "treasury", "rounding", "issue"}
# The source of money the administration gives by hand: its balance is minus everything given (core.adjustments).
_MAY_OWE = {"issue"}
MAX_UNITS = 2**63 - 1
RETRY_SECONDS = 120


def utc():
    return datetime.now(timezone.utc).isoformat()


def identifier(value, limit=200):
    if not isinstance(value, str) or not value or len(value) > limit or value != value.strip() or any(
        ord(c) < 32 or ord(c) == 127 for c in value
    ):
        raise HTTPException(422, "invalid_identifier")
    return value


def user(uid):
    return "user:" + identifier(uid)


def _account(value):
    kind, _, key = identifier(value, 260).partition(":")
    if kind not in _INTERNAL | {"user"}:
        raise HTTPException(422, "invalid_account")
    return kind, identifier(key, 240)


def digest(payload):
    def canonical(value):
        if isinstance(value, Decimal):
            return format(value, "f")
        raise TypeError("non_canonical_request")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False, default=canonical)
    return hashlib.sha256(encoded.encode()).hexdigest()


def key(scope, *ids):
    return identifier(scope, 60) + ":" + digest(ids)


async def _let_pass(tries: int) -> int:
    """Somebody else is writing the same record: a short random wait instead of running into him again and again."""
    await asyncio.sleep(random.uniform(0.3, 1) * min(0.2, 0.005 * 2 ** tries))
    return min(tries + 1, 6)


async def _with_transaction(session, callback):
    """The driver's own with_transaction gives up on a conflict found at the commit in some versions: it came out as an
    error («database unavailable»). Here the commit is retried by the MongoDB rules."""
    end, tries = time.monotonic() + RETRY_SECONDS, 0

    def again(exc, label):
        return isinstance(exc, PyMongoError) and exc.has_error_label(label) and time.monotonic() < end

    while True:
        started = session.start_transaction(read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"))
        if isawaitable(started):            # PyMongo; Motor starts it at once
            await started
        try:
            result = await callback(session)
        except BaseException as exc:
            if session.in_transaction:
                await session.abort_transaction()
            if again(exc, "TransientTransactionError"):
                tries = await _let_pass(tries)
                continue
            raise
        while True:
            try:
                await session.commit_transaction()
                return result
            except PyMongoError as exc:
                if again(exc, "UnknownTransactionCommitResult") and getattr(exc, "code", None) != 50:
                    continue                # the same commit again: it is applied once however many times it is sent
                if again(exc, "TransientTransactionError"):
                    tries = await _let_pass(tries)
                    break                   # nothing was written: the whole operation again
                raise


async def transact(db, callback):
    """One transaction; transient conflicts and uncertain commits are retried."""
    from core import atomic
    if atomic.active():
        atomic.bind(db)
        return await callback(atomic.session())
    try:
        async with await db.client.start_session() as session:
            return await _with_transaction(session, callback)
    except ConfigurationError as exc:
        raise HTTPException(503, "wallet_transactions_required") from exc
    except OperationFailure as exc:
        if exc.code in (20, 263, 303):
            raise HTTPException(503, "wallet_transactions_required") from exc
        raise


def _result(op, fingerprint):
    if op["request_hash"] != fingerprint:
        raise HTTPException(409, "operation_id_conflict")
    if op["status"] != "completed":
        raise HTTPException(409, "operation_in_progress")
    return op["result"]


class Command:
    def __init__(self, db, session, operation_id, actor, reason, reference_id, now):
        self.db = db
        self.session = session
        self.id = operation_id
        self.actor = actor
        self.reason = reason
        self.reference_id = reference_id
        self.common = {"schema_version": 1, "correlation_id": operation_id,
                       "created_at": now, "updated_at": now}
        self.lines = []

    async def _change_user(self, uid, asset, units, other_hold=0):
        field = _FIELDS[asset]
        users = self.db.users
        target = {"id": uid}
        projection = {field: 1, "id": 1, "wallet_address": 1, "lease_bonus_open": 1, "tender_reserved_micro": 1, "frozen_city_for_tenders": 1}
        row = await users.find_one(target, projection, session=self.session)
        if not row:
            raise HTTPException(404, "wallet_user_missing")
        raw = row.get(field)
        if raw is not None and (isinstance(raw, bool) or not isinstance(raw, (int, float))):
            raise HTTPException(409, "invalid_balance_storage")
        try:
            old = number(raw if raw is not None else 0)
            hold = number(other_hold)
            if units < 0 and asset == "real":
                from core.balance import locked_real
                hold += await locked_real(self.db, row, self.session)
        except ValueError as exc:
            raise HTTPException(409, "invalid_balance") from exc
        amount = grams(abs(units))
        expected = old + amount if units > 0 else old - amount
        if units < 0 and expected < hold:
            raise HTTPException(409, "insufficient_available_balance")
        if expected > grams(MAX_UNITS) or abs(Decimal(str(float(expected))) - expected) >= Decimal("0.000000000001"):
            raise HTTPException(409, "legacy_precision_limit")
        match = {**target, "_id": row["_id"], field: raw}
        if units < 0:
            match[field] = {"$eq": raw, "$gte": float(amount + hold)}
            if asset == "real":
                match["frozen_city_for_tenders"] = row.get("frozen_city_for_tenders")
        # A nullable legacy column needs an explicit initial value. Never set
        # a nonempty balance from a stale document. All writes are in session.
        update = ({"$set": {field: float(expected)}} if raw is None else
                  {"$inc": {field: float(amount) if units > 0 else -float(amount)}})
        after = await users.find_one_and_update(
            match, update, projection={field: 1}, return_document=ReturnDocument.AFTER, session=self.session)
        if after is None:
            raise HTTPException(409, "wallet_balance_conflict")
        # Preserve sub-micro legacy dust and remove binary addition drift.
        if after[field] != float(expected):
            corrected = await users.update_one(
                {"_id": row["_id"], field: after[field]}, {"$set": {field: float(expected)}}, session=self.session)
            if not corrected.matched_count:
                raise HTTPException(409, "wallet_rounding_conflict")
        if units < 0 and asset == "bonus" and row.get("lease_bonus_open"):
            import zero_business
            await zero_business.cap_lease_bonus(self.db, [uid, row.get("wallet_address")], float(expected),
                                                session=self.session)
        return float(expected)

    async def _change(self, account, asset, units, other_hold=0):
        kind, owner = _account(account)
        if kind == "user":
            return await self._change_user(owner, asset, units, other_hold)
        coll = self.db.wallet_accounts
        doc_id = key("account", account, asset)
        match = {"_id": doc_id, "account": account, "asset": asset}
        owes = kind in _MAY_OWE
        if owes:
            pass
        elif units < 0:
            match["available"] = {"$gte": -units}
        else:
            match["available"] = {"$gte": 0, "$lte": MAX_UNITS - units}
        result = await coll.find_one_and_update(
            match, {"$inc": {"available": units, "version": 1},
                    "$set": {"updated_at": self.common["updated_at"], "correlation_id": self.id},
                    "$setOnInsert": {"owner_type": kind, "owner_id": owner, "schema_version": 1,
                                     "created_at": self.common["created_at"]}},
            upsert=units > 0 or owes, return_document=ReturnDocument.AFTER, session=self.session)
        if not result or not isinstance(result["available"], int) or (result["available"] < 0 and not owes):
            raise HTTPException(409, "insufficient_account_balance")
        return result["available"]

    async def move(self, asset, source, destination, units, *, other_hold=0):
        if asset not in _FIELDS or source == destination or not isinstance(units, int) or isinstance(units, bool) or not 0 < units <= MAX_UNITS:
            raise HTTPException(422, "invalid_transfer")
        _account(source)
        _account(destination)
        units = int(units)
        before = await self._change(source, asset, -units, other_hold)
        after = await self._change(destination, asset, units)
        for side, account in (("debit", source), ("credit", destination)):
            n = len(self.lines) + 1
            self.lines.append({**self.common, "_id": key("line", self.id, n), "operation_id": self.id,
                               "line_no": n, "side": side, "account": account, "asset": asset,
                               "amount_micro": units, "source": self.reason, "reference_id": self.reference_id})
        return before, after

    async def event(self, name, payload):
        """One durable, non-monetary event per command and event name."""
        await self.db.wallet_outbox.insert_one({
            **self.common, "_id": key("event", self.id, identifier(name)), "operation_id": self.id,
            "event": name, "payload": payload, "status": "pending", "attempts": 0,
        }, session=self.session)


async def execute(db, operation_id, actor, reason, reference_id, payload, callback):
    """Idempotency claim, domain changes, accounting and response in one commit."""
    for value in (operation_id, actor, reason, reference_id):
        identifier(value)
    request_hash = digest([actor, reason, reference_id, payload])
    ops = db.wallet_operations
    lookup = {"_id": operation_id}
    existing = await ops.find_one(lookup)
    if existing is not None:
        return _result(existing, request_hash)

    async def run(session):
        previous = await ops.find_one(lookup, session=session)
        if previous is not None:
            return _result(previous, request_hash)
        cmd = Command(db, session, operation_id, actor, reason, reference_id, utc())
        await ops.insert_one({
            **lookup, **cmd.common, "operation_id": operation_id, "actor": actor, "reason": reason,
            "reference_id": reference_id, "request_hash": request_hash, "status": "processing",
        }, session=session)
        result = await callback(cmd)
        if cmd.lines:
            await db.wallet_ledger.insert_many(cmd.lines, ordered=True, session=session)
        res = await ops.update_one({**lookup, "status": "processing"},
                                   {"$set": {"status": "completed", "result": result,
                                             "line_count": len(cmd.lines), "updated_at": utc()}}, session=session)
        if res.matched_count != 1:
            raise HTTPException(409, "operation_state_conflict")
        return result

    try:
        return await transact(db, run)
    except DuplicateKeyError as exc:
        # A duplicate in a domain collection is never proof of a payment.
        committed = await ops.find_one(lookup)
        if committed is None:
            raise HTTPException(409, "duplicate_domain_key") from exc
        return _result(committed, request_hash)


async def transfer(db, operation_id, asset, from_account, to_account, amount, reason, reference_id, metadata=None):
    """Server-only API. Debit up, recipient down, fractions isolated per asset."""
    debit_units = micros(debit(amount))
    credit_units = micros(credit(amount))
    if not credit_units:
        raise HTTPException(422, "below_minimum_unit")
    payload = [asset, from_account, to_account, number(amount), metadata or {}]

    async def apply(cmd):
        await cmd.move(asset, from_account, to_account, credit_units)
        if debit_units > credit_units:
            await cmd.move(asset, from_account, "rounding:wallet", debit_units - credit_units)
        return {"operation_id": operation_id, "debit_micro": debit_units, "credit_micro": credit_units,
                "rounding_micro": debit_units - credit_units, "asset": asset}

    return await execute(db, operation_id, from_account, reason, reference_id, payload, apply)
