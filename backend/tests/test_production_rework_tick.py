"""Public tick tests, with transaction-only checks on an isolated local replica set."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from statistics import median
import time
from uuid import uuid4

from core.db_indexes import ensure_tick
import pytest
import mongomock_motor
from motor.motor_asyncio import AsyncIOMotorClient

import background_tasks as bt
import business_config as bc
from core import production as p, production_tick as tick, production_batch as batch

NOW = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)
PERIOD = int(NOW.timestamp()) // 60
MINUTE = timedelta(minutes=1)


def business(bid, owner="u", **overrides):
    return {"id": bid, "business_type": "helios", "level": 1, "owner": owner, "durability": 100,
            "last_tick": (NOW - MINUTE).isoformat(), "last_wear_update": (NOW - MINUTE).isoformat(),
            "shift_started_at": (NOW - MINUTE).isoformat(), "shift_ends_at": (NOW + timedelta(hours=5)).isoformat(),
            **overrides}


def setup(monkeypatch, fn, *, real=False):
    monkeypatch.setattr(bt, "TELEGRAM_ENABLED", False)
    monkeypatch.setattr(batch.smart_notify, "send_bg", lambda *args, **kwargs: None)
    if real:
        url = os.environ.get("GRAM_TEST_MONGO")
        if not url:
            pytest.skip("set GRAM_TEST_MONGO to an isolated local replica set")
        assert url.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:"))

    async def run():
        client = (AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000)
                  if real else mongomock_motor.AsyncMongoMockClient())
        db = client["test_gram_production_" + uuid4().hex]
        monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
        try:
            if real:
                assert (await client.admin.command("hello")).get("setName")
            await ensure_tick(db)
            await fn(db)
        finally:
            await client.drop_database(db.name)
            client.close()
    asyncio.run(run())


def test_validator_carry_survives_dry_run_and_replay(monkeypatch):
    async def go(db):
        day_inputs = bc.get_consumption_breakdown("validator", 1)
        await db.users.insert_one({"id": "u", "resources": dict(day_inputs)})
        await db.businesses.insert_one(business("v", business_type="validator"))
        user = await db.users.find_one({})
        biz = await db.businesses.find_one({})
        report = await bt.economic_tick(now=NOW, dry_run=True)
        assert report["dry_run"] and report["stats"]["outputs.neuro_core"] == 2083
        assert report["stats"]["legacy_businesses"] == 1
        assert report["stats"]["rounding_delta_micro.neuro_core"] == 2083
        assert await db.businesses.find_one({}) == biz
        assert await db.users.find_one({}) == user
        for collection in ("production_runs", "production_locks", "resource_transactions", "notifications"):
            assert await db[collection].count_documents({}) == 0
        summary = await bt.economic_tick(now=NOW)
        assert summary["total_production"] == {"neuro_core": .002083}
        # one minute of a day's recipe, rounded down to micro-units
        assert summary["total_consumption"] == {r: q * 10**6 // 1440 / 10**6 for r, q in day_inputs.items()}
        after = await db.businesses.find_one({})
        assert after["production_carry"]["neuro_core"] > 0
        assert after["produced_total"] == summary["total_production"]
        assert (await bt.economic_tick(now=NOW + timedelta(seconds=59)))["status"] == "already_completed"
        assert await db.businesses.find_one({}) == after
        assert await db.resource_transactions.count_documents({}) == 1
        for i in [1, 2]:
            await bt.economic_tick(now=NOW + i * MINUTE)
        assert (await db.users.find_one({}))["resources"]["neuro_core"] == .00625
        assert (await db.businesses.find_one({}))["production_carry"]["neuro_core"] == 0
    setup(monkeypatch, go)


@pytest.mark.parametrize("real", [False, True], ids=("mock", "replica"))
def test_twenty_competing_businesses_and_workers(monkeypatch, real):
    async def go(db):
        await db.users.insert_one({"id": "u", "wallet_address": "EQ-u", "email": "u@example.test",
                                   "resources": {"biomass": .02}})
        await db.businesses.insert_many([
            business(f"b{i:02d}", owner=("u", "EQ-u", "u@example.test")[i % 3]) for i in reversed(range(20))])
        results = await asyncio.gather(*(bt.economic_tick(now=NOW) for _ in range(20)))
        assert sum(r["status"] == "completed" for r in results) == 1
        assert all(r["status"] in ("completed", "already_completed", "busy") for r in results)
        assert await db.production_runs.count_documents({}) == 1
        assert await db.economic_snapshots.count_documents({}) == 1
        summary = await db.production_runs.find_one({})
        assert summary["owners_processed"] == 1 and summary["businesses_processed"] == 20
        assert summary["partial"] == 1 and summary["inputs"]["biomass"] == 20_000
        assert summary["skips"]["no_resources"] == 18
        user = await db.users.find_one({})
        assert user["inventory_version"] == 1 and user["resources"]["biomass"] == 0
        moves = [m async for m in db.resource_transactions.find({}).sort("business_id", 1)]
        assert [x["business_id"] for x in moves] == ["b00", "b01"]
        assert moves[0]["outputs_micro"]["energy"] == 76_388
        assert moves[1]["outputs_micro"]["energy"] < moves[0]["outputs_micro"]["energy"]
        assert sum(m["outputs_micro"]["energy"] for m in moves) == p.available(user["resources"], "energy")
    setup(monkeypatch, go, real=real)


def test_one_wear_writer_even_after_repair(monkeypatch):
    async def go(db):
        boost = {"effect_type": "wear_reduction", "effect_value": .75, "expires_at": (NOW + MINUTE).isoformat()}
        await db.users.insert_one({"id": "u", "resources": {"biomass": 26}, "active_resource_buffs": [boost]})
        await db.businesses.insert_one(business("b", durability=75))
        await bt.economic_tick(now=NOW)
        assert (await db.businesses.find_one({}))["durability"] == pytest.approx(75 - 30 * .75 / 1440)
        await db.businesses.update_one({}, {"$set": {"durability": 100}})
        assert (await bt.apply_global_durability_wear())["status"] == "disabled"
        assert (await db.businesses.find_one({}))["durability"] == 100
        await bt.economic_tick(now=NOW + MINUTE)
        assert (await db.businesses.find_one({}))["durability"] == pytest.approx(100 - 30 / 1440)
        assert bt.init_scheduler().get_job("durability_wear") is None
    setup(monkeypatch, go)


def test_trial_and_sandbox_never_produce_real_goods(monkeypatch):
    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"biomass": 26}})
        await db.businesses.insert_many([business("trial", is_trial=True), business("tutorial", tutorial=True),
                                         business("sale", on_sale=True), business("seized", is_seized=True),
                                         business("bankrupt", paused_reason="bankruptcy")])
        r = await bt.economic_tick(now=NOW)
        assert r["owners_processed"] == 0 and not r["total_production"]
        assert not await db.resource_transactions.count_documents({})
        assert not await db.businesses.count_documents({"production_period": {"$exists": True}})
    setup(monkeypatch, go)


def test_material_transferred_once_and_never_rounded_to_zero(monkeypatch):
    async def go(db):
        await db.users.insert_many([{"id": "u", "resources": {"energy": 259, "neurocode": 36}}, {"id": "patron"}])
        await db.businesses.insert_one(business("b", business_type="validator"))
        await db.contracts.insert_one({"id": "c", "type": "raw_material", "status": "active",
                                       "vassal_business_id": "b", "patron_id": "patron", "material_share": .15})
        await bt.economic_tick(now=NOW)
        transfer = await db.resource_transactions.find_one({})
        assert transfer["patron_micro"]["neuro_core"] == 312
        assert (await db.contracts.find_one({}))["total_patron_income"] == .000312
        assert (await db.users.find_one({"id": "u"}))["resources"]["neuro_core"] == .001771
        assert (await db.users.find_one({"id": "patron"}))["resources"]["neuro_core"] == .000312
    setup(monkeypatch, go)


def test_retry_bad_legacy_document_without_replaying_healthy_owner(monkeypatch):
    async def go(db):
        await db.users.insert_many([{"id": uid, "resources": {"biomass": 30}} for uid in ("bad", "good")])
        await db.businesses.insert_many([business("b", "bad", production_carry={"energy": p.DAY_US}),
                                         business("g", "good")])
        result = await bt.economic_tick(now=NOW)
        assert result["backlog"] == 1 and result["errors"] == 1
        assert await db.production_retries.count_documents({"status": "needs_review", "attempts": 1}) == 1
        assert await db.resource_transactions.count_documents({"user_id": "good"}) == 1
        assert (await db.users.find_one({"id": "bad"}))["resources"]["biomass"] == 30
    setup(monkeypatch, go)


@pytest.mark.parametrize("real", [False, True], ids=("mock", "replica"))
def test_recover_after_supply_before_snapshot(monkeypatch, real):
    async def go(db):
        await db.users.insert_many([
            {"id": "u", "resources": {"biomass": 50, "energy": 2}, "balance_ton": 0},
            {"id": "buyer", "resources": {}, "balance_ton": 1}])
        await db.businesses.insert_one(business("b"))
        await db.supply_contracts.insert_one({
            "id": "sc", "status": "active", "seller_id": "u", "buyer_id": "buyer", "amount_per_day": 1440,
            "price_per_10": 100, "resource_type": "energy", "sale_tax": True})
        finish = tick._complete
        async def crash(*args):
            raise RuntimeError("injected crash")
        monkeypatch.setattr(tick, "_complete", crash)
        with pytest.raises(RuntimeError, match="injected crash"):
            await bt.economic_tick(now=NOW)
        monkeypatch.setattr(tick, "_complete", finish)
        assert (await db.production_runs.find_one({}))["status"] == "running"
        assert await db.economic_snapshots.count_documents({}) == 0
        result = await bt.economic_tick(now=NOW)
        assert result["owners_processed"] == 1 and result["total_production"]["energy"] == .076388
        assert await db.wallet_ledger.count_documents({}) == 4         # buyer→seller and the sale tax, once each
        assert await db.resource_transactions.count_documents({}) == 2
        assert await db.economic_snapshots.count_documents({}) == 1
        buyer, seller = await db.users.find_one({"id": "buyer"}), await db.users.find_one({"id": "u"})
        assert buyer["balance_ton"] == .99 and buyer["resources"]["energy"] == 1
        # the tax of every other sale (10 % with no tax settings) — the seller gets 0.009 of 0.01
        assert seller["balance_ton"] == .009 and seller["resources"]["energy"] == 1.076388
        assert (await db.supply_contracts.find_one({}))["total_delivered"] == 1
        assert await db.platform_ledger.count_documents({"kind": "market_tax"}) == 1
    setup(monkeypatch, go, real=real)


def test_supply_contract_agreed_before_the_tax_keeps_its_terms(monkeypatch):
    async def go(db):
        await db.users.insert_many([
            {"id": "u", "resources": {"biomass": 50, "energy": 2}, "balance_ton": 0},
            {"id": "buyer", "resources": {}, "balance_ton": 1}])
        await db.businesses.insert_one(business("b"))
        await db.supply_contracts.insert_one({          # no `sale_tax`: offered before the tax was introduced
            "id": "sc", "status": "active", "seller_id": "u", "buyer_id": "buyer", "amount_per_day": 1440,
            "price_per_10": 100, "resource_type": "energy"})
        await bt.economic_tick(now=NOW)
        assert (await db.users.find_one({"id": "u"}))["balance_ton"] == .01
        assert await db.platform_ledger.count_documents({"kind": "market_tax"}) == 0
    setup(monkeypatch, go)


def test_free_business_contract_agreed_earlier_delivers_nothing_and_stops(monkeypatch):
    """Security review: a free lease must not hand its output to another account at a price it chose — a contract
    made before supply was barred for free businesses is cancelled at its next delivery, nothing moves."""
    async def go(db):
        await db.users.insert_many([
            {"id": "u", "resources": {"biomass": 50, "energy": 20}, "balance_ton": 0, "bonus_balance": 0},
            {"id": "alt", "resources": {}, "balance_ton": 1}])
        await db.businesses.insert_one(business("z", level=0, is_zero_business=True))
        await db.supply_contracts.insert_one({
            "id": "sc", "status": "active", "seller_id": "u", "buyer_id": "alt", "seller_business_id": "z",
            "amount_per_day": 14400, "price_per_10": 1, "resource_type": "energy", "sale_tax": True})
        await bt.economic_tick(now=NOW)
        assert (await db.supply_contracts.find_one({"id": "sc"}))["status"] == "cancelled"
        alt = await db.users.find_one({"id": "alt"})
        assert not alt["resources"].get("energy") and alt["balance_ton"] == 1
    setup(monkeypatch, go)


def test_free_business_cannot_offer_a_supply_contract(monkeypatch):
    import httpx
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from server_parts import server

    async def go(db):
        await db.businesses.insert_many([business("z", level=0, is_zero_business=True), business("b", owner="v")])
        await db.users.insert_one({"id": "u"})
        app = FastAPI()
        app.include_router(server.api_router)
        app.dependency_overrides[server.get_current_user] = lambda: SimpleNamespace(id="u")
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server, "get_user_identifiers",
                            AsyncMock(return_value={"user": {"id": "u"}, "ids": ["u"]}))
        offer = {"resource_type": "energy", "amount_per_day": 100, "price_per_10": 0.0001, "duration_days": 7,
                 "business_id": "z"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            r = await api.post("/api/contracts/create-supply", json=offer)
        assert r.status_code == 403 and not await db.supply_contracts.count_documents({})
    setup(monkeypatch, go)


@pytest.mark.parametrize("real", [False, True], ids=("mock", "replica"))
def test_supply_to_a_free_business_seller_pays_bonus_and_the_real_goes_to_the_treasury(monkeypatch, real):
    """Owner's rule on supply contracts too: a seller with a level-0 business gets the net (after tax) on the bonus
    balance; the buyer's real goes to the City (ledger bonus_settlement_real = the third-tier fund in the admin)."""
    async def go(db):
        await db.users.insert_many([
            {"id": "u", "resources": {"biomass": 50, "energy": 2}, "balance_ton": 0, "bonus_balance": 0},
            {"id": "buyer", "resources": {}, "balance_ton": 1}])
        await db.businesses.insert_one(business("b", level=0, is_zero_business=True))
        await db.supply_contracts.insert_one({
            "id": "sc", "status": "active", "seller_id": "u", "buyer_id": "buyer", "amount_per_day": 1440,
            "price_per_10": 100, "resource_type": "energy", "sale_tax": True})
        await bt.economic_tick(now=NOW)
        buyer, seller = await db.users.find_one({"id": "buyer"}), await db.users.find_one({"id": "u"})
        assert buyer["balance_ton"] == .99 and buyer["resources"]["energy"] == 1
        assert seller["balance_ton"] == 0 and seller["bonus_balance"] == .009
        fund = await db.platform_ledger.find_one({"kind": "bonus_settlement_real"})
        assert fund and fund["ton"] == .009 and fund["user_id"] == "buyer"
        assert (await db.businesses.find_one({"id": "b"})).get("lease_bonus_earned") == .009
    setup(monkeypatch, go, real=real)


def test_replica_repair_and_concurrent_inventory_change(monkeypatch):
    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"biomass": 26}})
        await db.businesses.insert_one(business("b", durability=55))
        attempts = 0
        write = batch.write_batch

        async def change_before_commit(collection, operations, session):
            nonlocal attempts
            if collection.name == "businesses":
                attempts += 1
                if attempts == 1:
                    # Independent commits after the owner's snapshot, before
                    # the transaction writes. Driver must retry from scratch.
                    await db.businesses.update_one({"id": "b"}, {"$set": {"durability": 100}})
                    await db.users.update_one({"id": "u"}, {"$set": {"resources.biomass": .005}})
            await write(collection, operations, session)

        monkeypatch.setattr(batch, "write_batch", change_before_commit)
        await bt.economic_tick(now=NOW)
        assert attempts >= 2
        b = await db.businesses.find_one({})
        u = await db.users.find_one({})
        assert b["durability"] == pytest.approx(100 - 30 / 1440)
        assert u["resources"]["biomass"] == 0
        assert u["resources"]["energy"] == pytest.approx(.005 * 110 / 26, abs=1e-6)
        assert await db.resource_transactions.count_documents({}) == 1
    setup(monkeypatch, go, real=True)


def test_replica_expired_worker_cannot_commit(monkeypatch):
    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"biomass": 26}})
        await db.businesses.insert_one(business("b"))
        initial = await db.users.find_one({})
        cfg = await tick._configuration(db)
        first = await tick.acquire(db, "old")
        assert first["token"] == "old"
        run, _ = await tick._start(db, PERIOD, NOW, "old")
        await db.production_locks.update_one({"_id": tick.LOCK}, {"$set": {"expires_at": tick.utcnow() - MINUTE}})
        assert (await tick.acquire(db, "new"))["token"] == "new"
        with pytest.raises(tick.LostLease):
            await tick._owner_batch(db, ["u"], run, cfg, "old", 1)
        assert await db.users.find_one({}) == initial
        assert await db.resource_transactions.count_documents({}) == 0
        assert not (await db.businesses.find_one({})).get("production_period")
        await tick._owner_batch(db, ["u"], run, cfg, "new", 1)
        assert await db.resource_transactions.count_documents({}) == 1
        assert (await db.production_locks.find_one({}))["token"] == "new"
    setup(monkeypatch, go, real=True)


def test_replica_rollback_between_business_and_user(monkeypatch):
    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"biomass": 26}})
        await db.businesses.insert_one(business("b"))
        original = await db.businesses.find_one({})
        write = batch.write_batch
        async def abort(collection, operations, session):
            if collection.name == "users":
                raise RuntimeError("interrupted inventory write")
            await write(collection, operations, session)
        monkeypatch.setattr(batch, "write_batch", abort)
        with pytest.raises(RuntimeError, match="interrupted inventory write"):
            await bt.economic_tick(now=NOW)
        assert await db.businesses.find_one({}) == original
        assert await db.resource_transactions.count_documents({}) == 0
        assert await db.economic_snapshots.count_documents({}) == 0
        monkeypatch.setattr(batch, "write_batch", write)
        # Reclaim the unfinished earlier period before the present one.
        await bt.economic_tick(now=NOW + MINUTE)
        assert await db.resource_transactions.count_documents({}) == 2
        assert await db.economic_snapshots.count_documents({}) == 2
        assert (await db.users.find_one({}))["resources"]["energy"] == .152777
    setup(monkeypatch, go, real=True)


def test_replica_owner_batches_exclude_10k_and_100k(monkeypatch):
    async def go(db):
        owners = 64
        await db.users.insert_many([{"id": f"owner{i:03d}", "resources": {"biomass": 25}} for i in range(owners)])
        await db.businesses.insert_many([business(f"biz{i:03d}", f"owner{i:03d}") for i in range(owners)])
        populated, offset = 0, 0
        for empty in (10_000, 100_000):
            while populated < empty:
                await db.users.insert_many([{"id": f"empty{i}", "resources": {}}
                                           for i in range(populated, populated + 2000)])
                populated += 2000
            keys = [f"owner{i:03d}" for i in range(batch.BATCH)]
            plan = await db.command({"explain": {"find": "users", "filter": batch.identity_query(keys),
                                                 "projection": batch.USER_FIELDS}, "verbosity": "executionStats"})
            examined = plan["executionStats"]["totalDocsExamined"]
            assert examined == batch.BATCH
            elapsed = []
            for _ in range(20):
                started = time.monotonic()
                result = await bt.economic_tick(now=NOW + offset * MINUTE)
                elapsed.append(time.monotonic() - started)
                stats = await db.production_runs.find_one({"_id": PERIOD + offset})
                offset += 1
                assert result["owners_processed"] == owners == stats["users_read"] == stats["candidate_rows_read"]
                assert stats["batches"] == 2 and not result["errors"] and not result["backlog"]
            p95 = sorted(elapsed)[18]
            print(f"owners={owners} without_business={empty} docs_examined={examined} "
                  f"runs=20 p50={median(elapsed):.4f}s p95={p95:.4f}s max={max(elapsed):.4f}s")
            assert p95 < 42
        assert await db.resource_transactions.count_documents({}) == owners * offset
    setup(monkeypatch, go, real=True)
