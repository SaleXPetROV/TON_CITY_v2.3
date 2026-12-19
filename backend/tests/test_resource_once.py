"""L6. Real transactions for all stock returns and pile collection."""
import asyncio
from types import SimpleNamespace
import httpx
import pytest
from fastapi import FastAPI, HTTPException
from test_wallet_commands import isolated
from core.dependencies import get_current_user
from routes.trash import create_trash_router
from core.lot_returns import cancel


def test_collect_over_http_once():
    async def run(db):
        app = FastAPI()
        app.include_router(create_trash_router(db))
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="u")
        await db.users.insert_one({"id":"u","resources":{"energy":2}})
        await db.trash_piles.insert_one({"id":"p","status":"ready","user_id":"u",
                                         "reward_resource":"energy","reward_qty":2})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as api:
            responses = await asyncio.gather(*(api.post("/api/trash/p/collect") for _ in range(20)))
            assert all(r.status_code == 200 and r.json() == responses[0].json() for r in responses), {(r.status_code,r.text) for r in responses}
        assert (await db.users.find_one({}))["resources"]["energy"] == 4
        assert await db.resource_transactions.count_documents({}) == 1
        assert not await db.trash_piles.count_documents({})
    isolated(run)


def test_stock_return_and_stale_preview():
    async def run(db):
        await db.users.insert_many([{"id":"u"}, {"id":"v"}])
        await db.market_listings.insert_one({"id":"L","seller_id":"u","amount":7,
                                              "resource_type":"energy","status":"active"})
        with pytest.raises(HTTPException) as exc:
            await cancel(db,"L","v")
        assert exc.value.status_code == 403
        with pytest.raises(HTTPException) as exc:
            await cancel(db,"L","staff",reason="review",expected=8)
        assert exc.value.status_code == 409
        assert (await db.market_listings.find_one({}))["status"] == "active"
        calls = await asyncio.gather(*(cancel(db,"L","staff",reason="review",expected=7) for _ in range(20)))
        assert sum(int(ok) for _,ok in calls) == 1
        assert all(r["amount"] == 7 for r,_ in calls)
        assert (await db.users.find_one({"id":"u"}))["resources"] == {"energy":7}
        assert "resources" not in await db.users.find_one({"id":"v"})
        assert await db.admin_logs.count_documents({"amount_returned":7}) == 1
        assert await db.resource_transactions.count_documents({}) == 1
        assert (await db.market_listings.find_one({}))["amount"] == 0
    isolated(run)
