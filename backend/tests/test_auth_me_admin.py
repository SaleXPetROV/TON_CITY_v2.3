"""/api/auth/me tells the app who the admin is by the same rule as the admin routes (owner, 21 Dec 2026: during
maintenance the works screen must never cover the admin). An admin recognised by ADMIN_WALLET has no is_admin
flag in the database, yet get_current_user marks them admin — the answer must say so too."""
import asyncio
import httpx
import pytest
from fastapi import FastAPI

mongomock_motor = pytest.importorskip("mongomock_motor")
from core.dependencies import get_current_user  # noqa: E402
from core.models import User  # noqa: E402
from routes.auth_wallet import create_auth_wallet_router  # noqa: E402


@pytest.mark.parametrize("flag,resolved,expected", [(True, True, True), (False, True, True), (False, False, False)])
def test_auth_me_reports_the_admin(flag, resolved, expected):
    async def go():
        db = mongomock_motor.AsyncMongoMockClient()["auth_me_admin"]
        await db.users.insert_one({"id": "u", "username": "boss", "wallet_address": "EQ_ADMIN", "is_admin": flag,
                                   "balance_ton": 0.0})
        app = FastAPI()
        app.include_router(create_auth_wallet_router(db))
        # get_current_user already applies the ADMIN_WALLET rule; `resolved` is its result
        app.dependency_overrides[get_current_user] = lambda: User(id="u", wallet_address="EQ_ADMIN", is_admin=resolved)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            r = await api.get("/api/auth/me")
        assert r.status_code == 200, r.text
        assert r.json()["is_admin"] is expected
    asyncio.run(go())
