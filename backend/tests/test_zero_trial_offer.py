"""Owner, 23 Dec 2026: a player who has used the free lease never sees a «0 $CITY» business to take — the map
shows every business at its price. The app learns it from the server (the same check as the claim itself),
on /api/users/me/businesses (the map) and /api/auth/me."""
import asyncio
import httpx
import pytest
from fastapi import FastAPI

mongomock_motor = pytest.importorskip("mongomock_motor")
from core.dependencies import get_current_user  # noqa: E402
from core.models import User  # noqa: E402
from routes.auth_wallet import create_auth_wallet_router  # noqa: E402


CASES = [
    ({}, None, True),                                                            # a new player
    ({"zero_trial_claim": {"business_id": "b", "status": "expired"}}, None, False),   # the lease was used
    ({"has_graduated_zero": True}, None, False),                                 # upgraded it to level 1
    ({}, {"type": "zero_trial", "status": "completed", "amount_ton": 0, "amount_city": 0}, False),  # old receipt
    ({"zero_trial_claim": {"business_id": "b", "status": "expired"}, "is_admin": True}, None, True),   # the admin
]


@pytest.mark.parametrize("fields,receipt,expected", CASES)
def test_the_server_says_whether_the_free_lease_is_offered(fields, receipt, expected):
    async def go():
        db = mongomock_motor.AsyncMongoMockClient()["zero_offer"]
        await db.users.insert_one({"id": "u", "username": "p", "balance_ton": 0.0, **fields})
        if receipt:
            await db.transactions.insert_one({"user_id": "u", **receipt})
        app = FastAPI()
        app.include_router(create_auth_wallet_router(db))
        app.dependency_overrides[get_current_user] = lambda: User(id="u", is_admin=bool(fields.get("is_admin")))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            mine, me = await api.get("/api/users/me/businesses"), await api.get("/api/auth/me")
        assert mine.status_code == 200 and me.status_code == 200, (mine.text, me.text)
        assert mine.json()["zero_trial_available"] is expected
        assert me.json()["zero_trial_available"] is expected
    asyncio.run(go())


def test_a_player_with_a_business_is_not_offered_the_free_lease():
    async def go():
        db = mongomock_motor.AsyncMongoMockClient()["zero_offer2"]
        await db.users.insert_one({"id": "u", "username": "p", "balance_ton": 0.0})
        await db.businesses.insert_one({"id": "b1", "owner": "u", "business_type": "helios", "level": 2})
        app = FastAPI()
        app.include_router(create_auth_wallet_router(db))
        app.dependency_overrides[get_current_user] = lambda: User(id="u")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            r = await api.get("/api/users/me/businesses")
        assert r.json()["zero_trial_available"] is False
    asyncio.run(go())
