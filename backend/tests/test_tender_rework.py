"""H1: genuine MongoDB contention, reserve audit and rollback."""
import asyncio
from types import SimpleNamespace
from datetime import datetime, timezone
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
from core import tender_escrow as te
from test_wallet_commands import isolated, balanced


async def seed(db):
    await db.users.insert_many([{"id": uid, "balance_ton": 10., "resources": {"energy": 20 if uid == "s" else 0}}
                                for uid in ("b", "s")])
    # the seller produces for the tender with a real (level 1) business: he is paid in real money
    # (a seller without a business, or a customer with a level-0 one, is paid in bonus — owner's rule)
    await db.businesses.insert_one({"id": "shop", "owner": "s", "level": 1, "business_type": "helios"})
    await db.tenders.insert_one({"id": "t", "buyer_id": "b", "total_amount_needed": 10, "current_filled_amount": 0,
                                 "status": "OPEN", "resource_type": "energy"})
    await db.tender_contracts.insert_one({"id": "c", "buyer_id": "b", "seller_id": "s", "seller_business_id": "shop",
        "tender_id": "t", "daily_amount": 10, "resource_type": "energy", "status": "PROPOSED",
        "price_per_unit": 10, "tax_rate": .1, "payment_hour": 0})
    await te.accept(db, "c", "b")
    assert (await db.users.find_one({"id": "s"}))["tender_reserved_micro"] == 100000
    assert (await db.users.find_one({"id": "b"}))["frozen_city_for_tenders"] == 200
    return await db.tender_contracts.find_one({})


def test_twenty_break_requests(monkeypatch):
    from routes import tenders
    async def run(db):
        await seed(db)
        monkeypatch.setattr(tenders, "db", db)
        for func in ("_emit_ws", "_contract_notify"):
            monkeypatch.setattr(tenders, func, AsyncMock())
        async def hit():
            try:
                return await tenders.break_contract("c", SimpleNamespace(reason="stop"), SimpleNamespace(id="b"))
            except HTTPException as exc:
                assert exc.status_code in (400,409), exc
        results = await asyncio.gather(*(hit() for i in range(20)))
        assert len([r for r in results if r]) == 1
        assert (await db.tender_contracts.find_one({}))["status"] == "BROKEN"
        for uid, cash in [("s",10.05),("b",9.9)]:
            u = await db.users.find_one({"id":uid})
            assert u["balance_ton"] == cash
            assert await te.checked_reserve(db, u, None) == u["frozen_city_for_tenders"] == 0
        assert (await db.tenders.find_one({}))["current_filled_amount"] == 0
        assert await db.platform_ledger.count_documents({"ton":.05}) == 1
        assert await db.tender_reserve_journal.count_documents({}) == 4
        await balanced(db)
    isolated(run)


def test_amend_and_delete():
    async def run(db):
        await seed(db)
        await db.tender_contracts.update_one({}, {"$set": {"pending_amendment": {"status":"PENDING","id":"a",
            "proposed_by_id":"b","new_daily_amount":12,"new_price_per_unit":20,"buyer_delta_city":-9999}}})
        await te.amend(db, "c","a","s")
        assert (await db.users.find_one({"id":"b"}))["frozen_city_for_tenders"] == 480
        assert await te.cancel_for_business(db, "shop") == 1
        assert await te.cancel_for_business(db, "shop") == 0
        assert await db.users.count_documents({"balance_ton":10,"frozen_city_for_tenders":0}) == 2
        await balanced(db)
    isolated(run)


def test_bad_reserve_blocks_break():
    async def run(db):
        await seed(db)
        await db.users.update_one({"id":"b"},{"$set":{"frozen_city_for_tenders":-2}})
        with pytest.raises(HTTPException) as exc:
            await te.terminate(db, "c","seller","manual",actor="s")
        assert exc.value.status_code == 409
        assert (await db.tender_contracts.find_one({}))["status"] == "ACTIVE"
        assert not await db.wallet_ledger.count_documents({})
    isolated(run)


def test_settlement_failure_and_concurrent_retry(monkeypatch):
    import deliveries
    async def run(db):
        c = await seed(db)
        now = datetime.now(timezone.utc)
        monkeypatch.setattr(deliveries, "dispatch", AsyncMock(side_effect=RuntimeError("shipment failure")))
        with pytest.raises(RuntimeError):
            await te.clear_delivery(db, c, now)
        assert not await db.wallet_ledger.count_documents({})
        assert (await db.users.find_one({"id":"s"}))["resources"]["energy"] == 20
        monkeypatch.setattr(deliveries, "dispatch", AsyncMock(return_value=None))
        calls = await asyncio.gather(*(te.clear_delivery(db,c,now) for i in range(12)))
        assert sum(int(ok) for _,ok in calls) == 1
        assert await db.transactions.count_documents({}) == 2
        assert await db.users.count_documents({"resources.energy":10}) == 2
        assert (await db.users.find_one({"id":"b"}))["balance_ton"] == 9.9
        assert (await db.users.find_one({"id":"s"}))["balance_ton"] == 10.09
        await balanced(db)
    isolated(run)
