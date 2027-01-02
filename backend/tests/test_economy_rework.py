"""Regression cases for the first GRAM CITY work packages. No external API or wallets."""
import asyncio
import os
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from mongomock_motor import AsyncMongoMockClient

from core import balance, dependencies
from core.money import debit, credit
from core.settlement import settle, escrow_part


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", False, None, "1e1000"])
def test_failed_amount_cannot_apply_extra_update(value):
    async def check():
        db = AsyncMongoMockClient().test
        await db.users.insert_one({"id": "p", "balance_ton": 1})
        r = await balance.debit_user_split(db, {"id": "p"}, value, extra_update={"$push": {"plots_owned": "a"}})
        assert not r["ok"]
        u = await db.users.find_one({})
        assert u["balance_ton"] == 1 and "plots_owned" not in u
    run(check())


def test_precision_and_conservation():
    assert debit("1.2345671") == Decimal("1.234568")
    assert credit("1.2345679") == Decimal("1.234567")
    for real in range(101):
        paid = {"from_real": real / 100, "from_bonus": (100 - real) / 100}
        for net in ("0.000001", "0.823419", "0.95", "1"):
            s = settle(paid, net)
            assert round(s.real + s.real_fee, 6) == paid["from_real"]
            assert round(s.bonus + s.bonus_fee, 6) == paid["from_bonus"]
            assert Decimal(str(s.proceeds)) + Decimal(s.rounding) == Decimal(net)
            assert s.real <= paid["from_real"] and s.bonus <= paid["from_bonus"]
    assert settle(paid, "0.95", bonus_only=True).real == 0
    with pytest.raises(ValueError):
        escrow_part(1, 0.9, 1.01)


def test_tender_appears_between_read_and_debit(monkeypatch):
    async def check():
        db = AsyncMongoMockClient().test
        await db.users.insert_one({"id": "p", "balance_ton": 1})
        db = SimpleNamespace(tender_contracts=db.tender_contracts, users=db.users)
        original = db.users.find_one_and_update

        async def after_reserve(*a, **kw):
            await db.users.update_one({"id": "p"}, {"$set": {"frozen_city_for_tenders": 800}})
            return await original(*a, **kw)

        monkeypatch.setattr(db.users, "find_one_and_update", after_reserve)
        result = await balance.debit_user_split(db, {"id": "p"}, 0.5)
        assert (await db.users.find_one({}))["frozen_city_for_tenders"] == 800
        assert not result["ok"]
        assert (await db.users.find_one({}))["balance_ton"] == 1
        await db.users.update_one({}, {"$set": {"frozen_city_for_tenders": -1}})
        assert not (await balance.debit_user_split(db, {"id": "p"}, 0.1))["ok"]
    run(check())


def test_parallel_debits_real_mongo():
    from motor.motor_asyncio import AsyncIOMotorClient
    url = os.getenv("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("set GRAM_TEST_MONGO to an isolated local replica set")
    assert url.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:"))

    async def check():
        client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000)
        db = client["test_gram_" + uuid4().hex]
        try:
            assert (await client.admin.command("hello")).get("setName")
            await db.users.insert_one({"id": "p", "balance_ton": 10, "frozen_city_for_tenders": 7000,
                                       "bonus_balance": 2})
            results = await asyncio.gather(*(balance.debit_user_split(db, {"id": "p"}, 1, use_bonus=i % 2 == 0)
                                             for i in range(50)))
            u = await db.users.find_one({})
            assert u["balance_ton"] >= 7 and u["bonus_balance"] >= 0
            assert sum(r["ok"] for r in results) == 12 - u["balance_ton"] - u["bonus_balance"]
            assert sum(r["ok"] for r in results) == 5
        finally:
            await client.drop_database(db.name)
            client.close()
    run(check())


def test_retired_urls(monkeypatch):
    from server_parts import server
    from routes.business_mgmt import create_business_mgmt_router

    async def check():
        db = AsyncMongoMockClient().test
        monkeypatch.setattr(server, "db", db)
        app = FastAPI()
        app.include_router(server.api_router)
        app.include_router(create_business_mgmt_router(db))
        async def player():
            return SimpleNamespace(id="player")
        for dep in (server.get_current_user, dependencies.get_current_user):
            app.dependency_overrides[dep] = player
        paths = ("/my/collect-all", "/income/collect-all", "/business/a/collect",
                 "/businesses/collect/a", "/economy/trade", "/plots/buy-resale/a", "/plots/resale",
                 "/income/pending", "/plots/confirm-purchase", "/businesses/confirm-build")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for path in paths:
                method = "GET" if path == "/income/pending" else "POST"
                results = await asyncio.gather(*(client.request(method, "/api" + path) for _ in range(100)))
                assert {r.status_code for r in results} == {410}, path
        assert await db.list_collection_names() == []
        assert not any("collect-all" in p or "buy-resale" in p or p.endswith("/economy/trade")
                       for p in server.app.openapi()["paths"])
    run(check())


@pytest.mark.parametrize("cash", [0, 0.4, 1])
def test_market_funding_and_referral(monkeypatch, cash):
    from server_parts import server
    import season
    import core.sale_notify
    async def check():
        db = AsyncMongoMockClient().test
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
        monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
        buyer = {"id": "b", "resources": {}}
        await db.users.insert_many([buyer, {"id": "s", "referrerId": "r"}, {"id": "r"}])
        await db.businesses.insert_one({"id": "biz", "level": 1, "owner": "s"})
        lot = {"id": "l", "seller_id": "s", "business_id": "biz", "resource_type": "chips",
               "price_per_unit": 1, "amount": 1}
        await server._settle_market_purchase(lot, buyer, "b", {"id": "b"}, 1, 1,
                                             {"from_real": cash, "from_bonus": 1-cash}, None)
        seller = await db.users.find_one({"id": "s"})
        assert seller.get("balance_ton", 0) == pytest.approx(cash * 0.9)
        assert seller.get("bonus_balance", 0) == pytest.approx((1-cash) * 0.9)
        assert (await db.users.find_one({"id": "r"})).get("balance_ton", 0) == pytest.approx(cash * 0.05)
        assert (await db.users.find_one({"id": "b"}))["resources"]["chips"] == 1
        await server._admin_buyout_apply_sale(lot, 1, "npc", "admin", city_market=True, payout="bonus")
        assert (await db.users.find_one({"id": "r"})).get("balance_ton", 0) == pytest.approx(cash * 0.05)
    run(check())


def test_market_buy_race_one_lot(monkeypatch):
    from server_parts import server
    import season
    import core.sale_notify
    from fastapi import HTTPException

    from test_wallet_commands import isolated
    async def check(db):
        await db.market_prices.insert_one({"type":"current","prices":{"chips":1000}})
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
        monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
        gate = asyncio.Barrier(20)

        async def room(user):
            await gate.wait()
            return 500
        monkeypatch.setattr(server, "_get_buyer_free_warehouse", room)
        ids = [f"b{i}" for i in range(20)]
        await db.users.insert_many([{"id": uid, "balance_ton": 0.4, "bonus_balance": 0.6} for uid in ids] + [{"id": "s"}])
        await db.businesses.insert_many([{"id": x, "level": 1, "owner": x} for x in ids + ["s"]])
        await db.market_listings.insert_one({"id": "one", "status": "active", "seller_id": "s",
                                             "amount": 1, "price_per_unit": 1, "resource_type": "chips"})
        buyers = [SimpleNamespace(id=uid, wallet_address=None) for uid in ids]
        request = server.BuyFromMarketRequest(listing_id="one", amount=1, request_id="once")
        results = await asyncio.wait_for(asyncio.gather(
            *(server.buy_from_market(request, buyer) for buyer in buyers), return_exceptions=True), 10)
        assert sum(isinstance(x, dict) and x["status"] == "purchased" for x in results) == 1, results
        assert sum(isinstance(x, HTTPException) and x.status_code in (400,409) for x in results) == 19
        s = await db.users.find_one({"id": "s"})
        b = await db.users.find_one({"resources.chips": 1})
        assert await db.users.count_documents({"balance_ton": 0.4, "bonus_balance": 0.6}) == 19
        assert b["balance_ton"] == b["bonus_balance"] == 0
        assert b["resources"]["chips"] == 1
        assert s["balance_ton"] == 0.36 and s["bonus_balance"] == 0.54
        assert await db.transactions.count_documents({"tx_type": "market_purchase"}) == 1
    isolated(check)


def test_spot_escrow_exact_and_insufficient(monkeypatch):
    import spot_market
    async def check():
        db = AsyncMongoMockClient().test
        monkeypatch.setattr(spot_market, "_db", db)
        await db.market_orders.insert_one({"id": "o", "status": "active", "escrow_ton": 1, "escrow_bonus_ton": 0.6})
        assert await spot_market._take_escrow("o", 1.01) is None
        assert await spot_market._take_escrow("o", 0.25) == {"real": 0.1, "bonus": 0.15}
        assert await spot_market._take_escrow("o", 0.75) == {"real": 0.3, "bonus": 0.45}
        assert await spot_market._take_escrow("o", 0.01) is None
        o = await db.market_orders.find_one({})
        assert o["escrow_ton"] == o["escrow_bonus_ton"] == 0
    run(check())

def test_retired_admin_and_warehouse(monkeypatch):
    from server_parts import server
    async def check():
        db = AsyncMongoMockClient().test
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_one({"id": "p", "wallet_address": "w", "balance_ton": 0.25})
        await db.withdrawals.insert_one({"id": "a", "user_wallet": "w", "amount": 5, "status": "pending"})
        app = FastAPI()
        app.include_router(server.api_router)
        app.dependency_overrides[server.get_current_user] = lambda: SimpleNamespace(id="p", is_admin=False, wallet_address=None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            path = "/api/admin/withdrawals/a/reject"
            assert (await api.post(path)).status_code == 403
            app.dependency_overrides[server.get_current_admin] = lambda: SimpleNamespace(id="ops")
            for method, url in [("POST", path), ("GET", "/api/warehouses/rentals"),
                                ("POST", "/api/warehouses/create-rental"), ("POST", "/api/warehouses/rent/x")]:
                results = await asyncio.gather(*(api.request(method, url) for _ in range(20)))
                assert {r.status_code for r in results} == {410}
            assert not any("/warehouses/rent" in p or "warehouses/create-rental" in p or
                           p.endswith("/{withdraw_id}/reject") for p in app.openapi()["paths"])
        assert (await db.users.find_one({}))["balance_ton"] == 0.25
        assert (await db.withdrawals.find_one({}))["status"] == "pending"
        assert not await db.warehouse_rentals.count_documents({})
    run(check())


def test_route_inventory_tonconnect_and_private_access_log(tmp_path):
    from server_parts import server
    from scripts.route_inventory import inventory, count_requests
    rows = inventory(server.app)
    schema = server.app.openapi()["paths"]
    ids = [route["operationId"] for item in schema.values() for route in item.values() if "operationId" in route]
    assert len(set(ids)) == len(ids)
    tc = [r for r in rows if r["path"].startswith(("/api/tonconnect-manifest", "/api/tonconnect-icon"))]
    assert len(tc) == 18
    assert {r["method"] for r in tc} == {"HEAD", "GET"}
    assert all(r["openapi"] for r in tc)
    count_requests(rows, [])
    assert all(r["hits_all"] == "" for r in rows)
    f = tmp_path / "access.log"
    f.write_text('127.0.0.1 - - "POST /api/warehouses/rent/secret-1?name=Alice HTTP/1.1" 410 42\n'
                 '127.0.0.1 - - "POST /api/warehouses/rent/secret-2 HTTP/1.1" 200 11\n')
    assert count_requests(rows, [f]) == {"unparsed": 0, "unmatched": 0}
    assert [r["hits_2xx"] for r in rows if r["hits_all"] == 2] == [1]
    assert "secret-1" not in repr(rows) and "Alice" not in repr(rows)


def test_retired_income_with_populated_wallet_and_pending_receipt(monkeypatch):
    from test_wallet_commands import isolated
    from server_parts import server
    from routes.business_mgmt import create_business_mgmt_router

    async def verify(db):
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_one({"id":"player", "wallet_address":"wallet", "balance_ton":6.5,
                                   "bonus_balance":8,"resources":{"energy":20},"plots_owned":["plot"]})
        await db.plots.insert_one({"id":"plot","owner":"player"})
        await db.businesses.insert_one({"id":"a","owner":"player","plot_id":"plot","level":1,
                                        "business_type":"helios","last_collection":"2025-01-01T00:00:00+00:00"})
        await db.transactions.insert_one({"id":"pending","from_address":"wallet","status":"pending",
                                          "plot_id":"plot","amount_ton":6.5})
        await db.platform_ledger.insert_one({"id":"baseline","ton":6.5})
        await db.wallet_ledger.insert_one({"_id":"existing","amount_micro":6500000})
        async def snapshot():
            return {k:await db[k].find({}).to_list(None) for k in await db.list_collection_names()}
        before = await snapshot()
        app = FastAPI()
        app.include_router(server.api_router)
        app.include_router(create_business_mgmt_router(db))
        async def player():
            return SimpleNamespace(id="player",wallet_address="wallet")
        for dep in (server.get_current_user,dependencies.get_current_user):
            app.dependency_overrides[dep] = player
        paths = ["my/collect-all","income/collect-all","business/a/collect","businesses/collect/a",
                 "income/pending","plots/confirm-purchase","businesses/confirm-build"]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as api:
            for path in paths:
                answers = await asyncio.gather(*(api.request("GET" if path=="income/pending" else "POST",
                    "/api/"+path,json={"transaction_id":"pending","blockchain_hash":"test"})
                    for _ in range(100)))
                assert {r.status_code for r in answers} == {410}
        assert await snapshot() == before
    isolated(verify)


def test_startup_challenge_index_can_be_applied_twice():
    from test_wallet_commands import isolated
    from security.security_router import _ensure_passkey_indexes
    async def verify(db):
        await _ensure_passkey_indexes(db)
        await _ensure_passkey_indexes(db)
        indexes = await db.passkey_challenges.index_information()
        assert indexes["expires_at_1"]["expireAfterSeconds"] == 300
    isolated(verify)
