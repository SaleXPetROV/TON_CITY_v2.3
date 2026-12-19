"""One MongoDB session for legacy trade callbacks and nested wallet commands."""
import asyncio
import inspect
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import partial

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError, OperationFailure

from core import wallet

_scope = ContextVar("trade_session", default=None)


def active():
    state = _scope.get()
    return state is not None and state[0] is asyncio.current_task()


def session():
    return _scope.get()[1] if active() else None


class Collection:
    def __init__(self, source, txn):
        self.source, self.txn = source, txn

    def __getattr__(self, name):
        method = getattr(self.source, name)
        if not callable(method):
            return method

        def invoke(*args, **kwargs):
            if session() is not self.txn or kwargs.get("session") not in (None, self.txn):
                raise RuntimeError("trade_session_mismatch")
            kwargs["session"] = self.txn
            return method(*args, **kwargs)
        return invoke


class Database:
    def __init__(self, db):
        self.source, self.client, self.name = db, db.client, db.name

    def __getitem__(self, name):
        coll = self.source[name]
        # The book mutex must be visible to other writers before the transaction commits.
        return Collection(coll, session()) if active() and name != "market_locks" else coll

    __getattr__ = __getitem__


def bind(db):
    if not active() or isinstance(db, Database):
        return db
    if session() is not None and db.client is not session().client:
        raise RuntimeError("trade_client_mismatch")
    return Database(db)


def later(fn, *args, **kwargs):
    if active():
        _scope.get()[2].append(partial(fn, *args, **kwargs))
    else:
        fn(*args, **kwargs)


async def run(db, work):
    if active():
        return await work(bind(db))

    async def attempt(txn):
        effects = []
        token = _scope.set((asyncio.current_task(), txn, effects))
        try:
            return await work(bind(db)), effects
        finally:
            _scope.reset(token)

    result, effects = await wallet.transact(db, attempt)
    for effect in effects:
        try:
            value = effect()
            if inspect.isawaitable(value):
                await value
        except Exception:
            logging.exception("Post-commit notification failed")
    return result


async def once(db, scope, actor, request_id, payload, callback):
    key = wallet.key(scope, actor, wallet.identifier(request_id))
    fingerprint = wallet.digest(payload)

    def replay(row):
        if row["hash"] != fingerprint:
            raise HTTPException(409, "operation_id_conflict")
        return row["result"]

    async def apply(store):
        old = await store.operation_receipts.find_one({"_id": key})
        if old:
            return replay(old)
        await store.operation_receipts.insert_one({"_id": key, "actor": actor, "scope": scope,
            "hash": fingerprint, "created_at": datetime.now(timezone.utc).isoformat()})
        result = await callback(store, key)
        await store.operation_receipts.update_one({"_id": key}, {"$set": {"result": result, "status": "completed"}})
        return result

    try:
        return await run(db, apply)
    except (DuplicateKeyError, OperationFailure) as error:
        if not isinstance(error, DuplicateKeyError) and not error.has_error_label("TransientTransactionError"):
            raise
        old = await db.operation_receipts.find_one({"_id": key})
        if not old:
            raise
        return replay(old)
