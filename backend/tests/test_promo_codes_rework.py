import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError

from core import promo_codes as pc
from scripts.economy_indexes import migrate
from test_wallet_commands import balanced, isolated


async def setup(db, maximum=10):
    await migrate(db, apply=True)
    await db.users.insert_many([{"id": "owner", "balance_ton": 20, "bonus_balance": 200,
                                 "frozen_city_for_tenders": 5000}] + [{"id": str(i)} for i in range(100)])
    req = pc.PromoCreateRequest(name="First promo", code=" code ", amount="0.35", max_uses=maximum)
    promo = await pc.create(db, "owner", req)
    assert promo == await pc.create(db, "owner", req) and not promo["is_active"]
    return promo


async def fund(db, maximum=10):
    promo = await setup(db, maximum)
    res = await pc.fund(db, "owner", promo["id"], maximum * 350000)
    assert res == await pc.fund(db, "owner", promo["id"], maximum * 350000)
    return promo


def test_fifty_replays_one_user():
    async def run(db):
        promo = await fund(db)
        results = await asyncio.gather(*(pc.activate(db, "0", " code ") for _ in range(50)))
        assert all(r == results[0] for r in results)
        assert results[0]["new_balance"] == 0.35
        assert (await db.promos.find_one({}))["current_uses"] == 1
        assert await db.promo_uses.count_documents({}) == 1
        assert await db.transactions.count_documents({"type": "promo_activation"}) == 1
        assert (await db.users.find_one({"id": "0"}))["balance_ton"] == 0.35
        assert (await db.users.find_one({"id": "owner"}))["balance_ton"] == 16.5
        res = await pc.close(db, "owner", promo["id"])
        assert res["refunded"] == 3.15 and res == await pc.close(db, "owner", promo["id"])
        assert (await db.users.find_one({"id": "owner"}))["balance_ton"] == 19.65
        assert results[0] == await pc.activate(db, "0", "code")
        assert await db.promo_uses.count_documents({}) == 1
        assert await pc.list_open(db) == {"promos": []}
        with pytest.raises(HTTPException):
            await pc.activate(db, "1", "code")
        await balanced(db)
    isolated(run)


def test_hundred_users_ten_rewards():
    async def run(db):
        promo = await fund(db)
        results = await asyncio.gather(*(pc.activate(db, str(i), "CODE") for i in range(100)),
                                       return_exceptions=True)
        assert sum(isinstance(r, dict) for r in results) == 10, [str(r) for r in results[:4]]
        assert all(isinstance(r, dict) or isinstance(r, HTTPException) and
                   r.detail == "Лимит промокода исчерпан" for r in results), set(map(str, results))
        assert await db.users.count_documents({"balance_ton": 0.35}) == 10
        assert await db.promo_uses.count_documents({}) == 10
        assert await db.transactions.count_documents({"type": "promo_activation"}) == 10
        assert (await db.promos.find_one({}))["current_uses"] == 10
        assert (await db.wallet_accounts.find_one({}))["available"] == 0
        assert (await pc.close(db, "owner", promo["id"]))["refunded"] == 0
        await balanced(db)
    isolated(run)


def test_abort_after_payment_and_retry(monkeypatch):
    async def run(db):
        await fund(db)
        with monkeypatch.context() as m:
            m.setattr(pc, "_history", AsyncMock(side_effect=RuntimeError("write rejected")))
            with pytest.raises(RuntimeError, match="write rejected"):
                await pc.activate(db, "1", "CODE")
        assert (await db.promos.find_one({}))["current_uses"] == 0
        assert not await db.promo_uses.count_documents({})
        assert (await db.wallet_accounts.find_one({}))["available"] == 3500000
        assert "balance_ton" not in await db.users.find_one({"id": "1"})
        assert (await pc.activate(db, "1", "CODE"))["amount"] == 0.35
        await balanced(db)
    isolated(run)


def test_legacy_not_funded_and_confirmed_debit_only():
    async def run(db):
        promo = await setup(db, 50)
        pid = promo["id"]
        await db.promos.update_one({}, {"$set": {"is_active": True}, "$unset": {"funding_status": 1}})
        with pytest.raises(HTTPException, match="бюджета"):
            await pc.activate(db, "1", "code")
        with pytest.raises(HTTPException, match="сумму резерва"):
            await pc.fund(db, "owner", pid, 1)
        with pytest.raises(HTTPException, match="insufficient_available_balance"):
            await pc.fund(db, "owner", pid, 17500000)
        assert (await db.users.find_one({"id": "owner"}))["bonus_balance"] == 200
        assert not await db.wallet_reserves.count_documents({})
        assert not await db.wallet_ledger.count_documents({})
    isolated(run)


def test_eligibility_checked_inside_transaction():
    async def run(db):
        await fund(db)
        for value in ({"expires_at": "2020-01-01T00:00:00Z"}, {"starts_at": "2099-01-01T00:00:00Z"},
                      {"eligible_user_ids": ["4"]}, {"expires_at": "bad date"}):
            await db.promos.update_one({}, {"$set": value})
            with pytest.raises(HTTPException):
                await pc.activate(db, "1", "code")
            await db.promos.update_one({}, {"$unset": value})
        await db.users.update_one({"id": "1"}, {"$set": {"is_blocked": True}})
        with pytest.raises(HTTPException):
            await pc.activate(db, "1", "code")
        assert not await db.promo_uses.count_documents({})
        assert (await db.promos.find_one({}))["current_uses"] == 0
    isolated(run)


def test_preflight_archives_history_and_preserves_uses():
    async def run(db):
        await db.promos.insert_one({"id": "p", "code": "TRY", "is_active": True, "name": "Legacy",
                                    "max_uses": 3, "amount": 1, "current_uses": 2})
        for i in range(2):
            await db.promo_uses.insert_one({"promo_id": "p", "user_id": "old", "used_at": str(i), "amount": 1})
        r = await migrate(db)
        assert not r["applied"] and r["preflight"]["archive_candidates"] == 1
        with pytest.raises(RuntimeError, match="require review"):
            await migrate(db, apply=True)
        assert await db.promo_uses.count_documents({}) == 2
        report = await migrate(db, apply=True, archive_duplicates=True)
        assert report["archived"] == 1
        assert (await db.promo_uses_archive.find_one({}))["original"]["used_at"] == "1"
        assert not (await migrate(db, apply=True))["archived"]
        assert (await db.promo_uses.index_information())["promo_id_1_user_id_1"]["unique"]
        await db.users.insert_many([{"id": "old"}, {"id": "new"}, {"id": "owner", "balance_ton": 2}])
        await pc.fund(db, "owner", "p", 1000000)
        with pytest.raises(HTTPException, match="already_claimed"):
            await pc.activate(db, "old", "try")
        assert (await pc.activate(db, "new", "try"))["amount"] == 1
        assert (await db.promos.find_one({}))["current_uses"] == 3
        assert "balance_ton" not in await db.users.find_one({"id": "old"})
    isolated(run)


@pytest.mark.parametrize("value", [True, -1, 0, 0.00000001, "NaN", "inf"])
def test_invalid_amount(value):
    with pytest.raises(ValidationError):
        pc.PromoCreateRequest(name="a", amount=value)


def test_api_body_query_and_finance_rbac(monkeypatch):
    from server_parts import server

    async def run(db):
        await migrate(db, apply=True)
        await db.users.insert_one({"id": "owner", "balance_ton": 5, "roles": ["support"], "is_admin": True})
        await db.users.insert_one({"id": "u"})
        app = FastAPI()
        app.include_router(server.admin_router)
        app.include_router(server.api_router)
        admin = SimpleNamespace(id="owner", is_admin=True, email=None)
        app.dependency_overrides[server.get_current_admin] = lambda: admin
        app.dependency_overrides[server.get_current_user] = lambda: SimpleNamespace(id="u")
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server, "get_user_identifiers", AsyncMock(return_value={"user": {"id": "u"}}))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            post = {"name": "Try", "amount": "0.001", "max_uses": 3}
            path = "/api/admin/promo/create"
            assert (await api.post(path, json=post)).status_code == 403
            await db.users.update_one({"id": "owner"}, {"$set": {"roles": ["finance"]}})
            draft = (await api.post(path, json=post)).json()
            assert draft["required_micro"] == 3000, draft
            path = "/api/admin/promo/" + draft["id"] + "/fund"
            assert (await api.post(path, json={"confirmed_micro": 3000})).status_code == 200
            r = await api.post("/api/promo/activate", json={"code": "try"})
            again = await api.post("/api/promo/activate?code=TRY")
            assert r.status_code == again.status_code == 200 and r.json() == again.json()
            assert r.json()["amount"] == 0.001
        await balanced(db)
    isolated(run)

