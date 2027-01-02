"""All transaction tests use disposable local databases, never external wallets."""
import asyncio
import os
from collections import defaultdict
from uuid import uuid4

import pytest
from fastapi import HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from mongomock_motor import AsyncMongoMockClient

from core import claims, wallet
from core.money import micros


def isolated(coro):
    url = os.environ.get("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("set GRAM_TEST_MONGO to a local replica set")
    assert url.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:"))

    async def run():
        client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000)
        db = client["test_gram_wallet_" + uuid4().hex]
        try:
            assert (await client.admin.command("hello")).get("setName")
            # a game that has always run this version: no payment is «from before the update»
            await db.system_status.insert_one({"_id": "deposit_cutoff", "utime": 0, "at": "", "requests_closed": True})
            await coro(db)
        finally:
            await client.drop_database(db.name)
            client.close()

    asyncio.run(run())


async def balanced(db):
    sums = defaultdict(int)
    lines = defaultdict(list)
    async for line in db.wallet_ledger.find({}):
        oid = line["operation_id"]
        lines[oid].append(line["line_no"])
        assert line["amount_micro"] > 0
        sums[oid, line["asset"]] += line["amount_micro"] * (1 if line["side"] == "credit" else -1)
    assert not any(sums.values())
    async for op in db.wallet_operations.find({}):
        assert op["status"] == "completed"
        assert sorted(lines.pop(op["_id"], [])) == list(range(1, op["line_count"] + 1))
    assert not lines


async def seed(db):
    await db.users.insert_many([{"id": "p", "balance_ton": 10, "bonus_balance": 0.3,
                                "frozen_city_for_tenders": 7000}, {"id": "r", "balance_ton": None}])
    for name in ("wallet_accounts", "wallet_operations", "wallet_reserves", "wallet_ledger"):
        await db.create_collection(name)


def pay(db, oid="t", amount="0.1", asset="real"):
    return wallet.transfer(db, oid, asset, "user:p", "user:r", amount, "test", "purchase")


@pytest.mark.parametrize("bad", [0, -1, True, None, "NaN", "1e50", "0.0000001", "Infinity"])
def test_invalid_amount(bad):
    async def run():
        db = AsyncMongoMockClient().test
        with pytest.raises((ValueError, HTTPException)):
            await pay(db, amount=bad)
        assert not await db.list_collection_names()
    asyncio.run(run())


def test_retry_real():
    async def run(db):
        await seed(db)
        results = await asyncio.gather(*(pay(db, amount="0.1000001") for _ in range(50)))
        assert all(r == results[0] for r in results)
        assert results[0]["rounding_micro"] == 1
        assert (await db.users.find_one({"id": "p"}))["balance_ton"] == 9.899999
        assert (await db.users.find_one({"id": "r"}))["balance_ton"] == 0.1
        assert (await db.wallet_accounts.find_one({}))["available"] == 1
        assert await db.wallet_operations.count_documents({}) == 1
        assert await db.wallet_ledger.count_documents({}) == 4
        with pytest.raises(HTTPException, match="operation_id_conflict"):
            await pay(db, amount=0.2)
        await balanced(db)
    isolated(run)


def test_same_balance_different_purchases_real():
    async def run(db):
        await seed(db)
        results = await asyncio.gather(*(pay(db, str(i), 0.5) for i in range(20)), return_exceptions=True)
        assert sum(isinstance(r, dict) for r in results) == 6
        assert all(isinstance(r, dict) or isinstance(r, HTTPException) and
                   r.detail == "insufficient_available_balance" for r in results), results
        assert (await db.users.find_one({"id": "p"}))["balance_ton"] == 7
        assert (await db.users.find_one({"id": "r"}))["balance_ton"] == 3
        await balanced(db)
    isolated(run)


def test_failure_rolls_back_real():
    async def run(db):
        await seed(db)
        async def fail(cmd):
            await cmd.move("real", "user:p", "user:r", 1_000_000)
            await claims.claim(cmd, db.test_claims, {"user_id": "p", "event": "daily"})
            await cmd.event("test", {"ok": True})
            raise RuntimeError("forced after writes")
        with pytest.raises(RuntimeError, match="forced"):
            await wallet.execute(db, "t", "p", "buy", "a", {}, fail)
        assert (await db.users.find_one({"id": "p"}))["balance_ton"] == 10
        assert (await db.users.find_one({"id": "r"}))["balance_ton"] is None
        for collection in ("wallet_operations", "wallet_outbox", "wallet_ledger", "test_claims"):
            assert not await db[collection].count_documents({})
        await pay(db)
        await balanced(db)
    isolated(run)


def test_reserve_partial_settle_release_real():
    async def run(db):
        await seed(db)
        async def reserve(cmd):
            return {"id": await claims.reserve(cmd, "order", "user:p", "bonus", micros("0.3"))}
        result = await wallet.execute(db, "a", "p", "reserve", "order", {}, reserve)
        hid = result["id"]
        assert (await db.users.find_one({"id": "p"}))["bonus_balance"] == 0
        async def partial(cmd):
            return await claims.settle(cmd, hid, [("user:r", 90_000), ("fees:market", 10_000)])
        async def release(cmd):
            return await claims.settle(cmd, hid)
        assert (await wallet.execute(db, "b", "p", "fill", "order", {}, partial))["remaining_micro"] == 200_000
        releases = await asyncio.gather(*(wallet.execute(db, "c", "p", "cancel", "order", {}, release)
                                          for _ in range(10)))
        assert all(r["amount"] == 0.2 for r in releases)
        with pytest.raises(HTTPException, match="reserve_not_open"):
            await wallet.execute(db, "d", "p", "cancel", "order", {}, release)
        assert (await db.users.find_one({"id": "p"}))["bonus_balance"] == 0.2
        recipient = await db.users.find_one({"id": "r"})
        assert recipient["balance_ton"] is None and recipient["bonus_balance"] == 0.09
        assert (await db.wallet_accounts.find_one({"account": "fees:market"}))["available"] == 10_000
        assert (await db.wallet_reserves.find_one({}))["status"] == "released"
        await balanced(db)
    isolated(run)

