"""C4 – exercise the actual ASGI router and middleware, no external HTTP.

GRAM_TUTORIAL_REAL=1 runs the same tests on a disposable MongoDB on loopback.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import re
import uuid

import httpx
import jwt
import pytest
import pytest_asyncio
from fastapi import FastAPI
from mongomock_motor import AsyncMongoMockClient
from motor.motor_asyncio import AsyncIOMotorClient

import quests
from routes.tutorial import auto_complete_expired_tutorials, create_tutorial_router
from tutorial_guard import TutorialGuardMiddleware
from tutorial_steps import TUTORIAL_STEP_IDS

pytestmark = pytest.mark.asyncio

BASE = "/api/tutorial"
UID = "new-player"
SECRET = "test-key-not-for-real-sessions-000000000"
ORIGINAL = {"biomass": 17, "neuro_core": 10, "energy": 91}


def token_for(uid):
    return jwt.encode({"sub": uid}, SECRET, algorithm="HS256")


@pytest_asyncio.fixture
async def lab(monkeypatch):
    if os.getenv("GRAM_TUTORIAL_REAL") == "1":
        url = os.getenv("GRAM_TEST_MONGO", "mongodb://127.0.0.1:27981")
        if not re.fullmatch(r"mongodb://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?/?", url):
            pytest.fail("GRAM_TEST_MONGO must point to a local test server, without a database or credentials")
        mongo = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000, directConnection=True)
    else:
        mongo = AsyncMongoMockClient()
    db = mongo[f"test_gram_tutorial_{uuid.uuid4().hex}"]
    monkeypatch.setenv("TUTORIAL_ENABLED", "1")
    monkeypatch.setenv("ONBOARDING_MODE", "tutorial")
    monkeypatch.setattr(quests, "_DB", db)
    try:
        await db.users.insert_one({"id": UID, "resources": dict(ORIGINAL), "xp": 27, "balance_ton": 3.5})
        await db.users.insert_one({"id": "other", "resources": {}})
        app = FastAPI()
        app.include_router(create_tutorial_router(db, SECRET))
        app.add_middleware(TutorialGuardMiddleware, db=db, secret_key=SECRET)

        @app.api_route("/api/{action:path}", methods=["POST", "PUT", "DELETE", "PATCH", "GET"])
        async def sample_operation(action: str):
            return {"action": action}

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
            headers={"Authorization": f"Bearer {token_for(UID)}"},
        ) as api:
            yield db, api
    finally:
        await mongo.drop_database(db.name)
        mongo.close()


async def player(db):
    return await db.users.find_one({"id": UID})


async def post(api, action, **data):
    res = await api.post(f"{BASE}/{action}", json=data)
    assert res.status_code == 200, (action, res.text)
    return res.json()


async def status(api):
    res = await api.get(f"{BASE}/status")
    assert res.status_code == 200, res.text
    return res.json()


async def reach(api, target):
    """Drive the tour using the same actions as the client."""
    state = await status(api)
    if not state["active"]:
        await post(api, "start")
        state = await status(api)
    for _ in TUTORIAL_STEP_IDS:
        step = state["current_step_id"]
        if step == target:
            return state
        if step == "fake_buy_plot":
            p = state["state"]["tutorial_plot"]
            await post(api, "fake-buy-plot", x=p["x"], y=p["y"])
        elif step == "buy_lot":
            await post(api, "buy-lot", amount=5)
        elif step == "create_lot":
            await post(api, "create-lot", resource_type="neuro_core", amount=4, price_per_unit=0.1)
        else:
            await post(api, "advance", step_id=step)
        state = await status(api)
    pytest.fail(f"unreachable tutorial step {target}")


async def test_real_inventory_never_enters_the_tour(lab):
    db, api = lab
    state = await reach(api, "create_lot")
    assert (await player(db))["resources"] == ORIGINAL
    assert state["state"]["granted_resources"] == {"biomass": 50, "neuro_core": 5}
    assert (await api.get(f"{BASE}/seed-lot")).json()["lot"] is None
    await post(api, "create-lot", resource_type="neuro_core", amount=4, price_per_unit=0.1)
    state = (await status(api))["state"]
    assert state["granted_resources"] == {"biomass": 50, "neuro_core": 1}
    assert state["fake_listing"]["amount"] == 4
    assert state["fake_business"]["work_status"] == "working"
    assert await db.businesses.count_documents({}) == 0
    assert await db.market_listings.count_documents({}) == 0
    assert "tutorial_snapshot" not in await player(db)


@pytest.mark.parametrize("exit_action", ["abandon", "reset", "finish"])
async def test_live_changes_survive_every_exit(lab, exit_action):
    db, api = lab
    await reach(api, "finish")
    await db.users.update_one({"id": UID}, {"$inc": {
        "resources.energy": -9, "resources.biomass": -7, "resources.neuro_core": 22,
        "resources.quartz": 6, "xp": 9, "balance_ton": 1.0,
    }})
    await post(api, exit_action, **({"t3_choice": "gold_bill"} if exit_action == "finish" else {}))
    u = await player(db)
    expected = {"biomass": 10, "neuro_core": 32, "energy": 82, "quartz": 6}
    if exit_action == "finish":
        expected["gold_bill_tutorial"] = 1
    assert u["resources"] == expected
    assert u["xp"] == 36 and u["balance_ton"] == 4.5
    assert "tutorial_state" not in u
    assert u["tutorial_status"] == "completed" and not u["tutorial_active"]


async def test_completed_is_terminal_even_after_reset(lab):
    db, api = lab
    await reach(api, "finish")
    assert (await post(api, "finish", t3_choice="gold_bill"))["t3_reward"] == "gold_bill"
    await post(api, "reset")
    await post(api, "start")
    assert (await status(api))["completed"]
    await post(api, "finish", t3_choice="war_protocol")
    await post(api, "mark-skipped", t3_choice="neuro_core")
    assert (await player(db))["resources"] == {**ORIGINAL, "gold_bill_tutorial": 1}


async def test_guard_checks_real_routes_and_cookie_auth(lab):
    _, api = lab
    await post(api, "start")
    for route in ["market/order", "market/cancel", "market/land/buy", "trade/spot", "trade/contract",
                  "p2p/transfer", "tenders", "tenders/contracts/1/accept", "business/1/upgrade",
                  "businesses/upgrade-warehouse", "blackout/contribute", "business/1/capture",
                  "island/buy/1/2", "cities/gram/plots/4/5/buy", "credit/apply", "withdraw/instant",
                  "contracts/propose", "cooperation/create", "alliances/accept/id"]:
        r = await api.post(f"/api/{route}")
        assert r.status_code == 403 and r.json()["detail"] == "tutorial_action_blocked", route
        assert (await api.get(f"/api/{route}")).status_code == 200
    for verb, route in [("DELETE", "market/listing/id"), ("PATCH", "tenders/id"), ("PUT", "market/order")]:
        assert (await api.request(verb, f"/api/{route}")).status_code == 403
    for route in ["chat/send", "stats/heartbeat", "business/calculate-sale-tax",
                  "businesses/check-resources", "profile/settings", "marketplace-info"]:
        assert (await api.post(f"/api/{route}")).status_code == 200, route
    api.headers["Authorization"] = f"Bearer {token_for('other')}"
    assert (await api.post("/api/market/buy")).status_code == 200
    api.cookies.set("access_token", token_for(UID))
    assert (await api.post("/api/market/buy")).status_code == 403
    del api.headers["Authorization"]
    assert (await api.post("/api/market/buy")).status_code == 403
    await post(api, "abandon")
    assert (await api.post("/api/market/buy")).status_code == 200


async def test_twenty_starts_and_reset_interleavings_share_one_session(lab):
    db, api = lab
    starts = await asyncio.gather(*(post(api, "start") for _ in range(20)))
    assert sum(not s["already_active"] for s in starts) == 1
    sid = starts[0]["session_id"]
    assert sid and {s["session_id"] for s in starts} == {sid}
    assert (await api.get(f"{BASE}/seed-lot")).json()["lot"]["amount"] == 5
    await reach(api, "observe_listing")
    results = await asyncio.gather(*(post(api, "start" if i % 2 else "reset") for i in range(20)))
    assert sum(bool(s.get("reset")) for s in results) == 1
    assert {s["session_id"] for s in results} == {sid}
    assert (await post(api, "start"))["already_completed"]
    u = await player(db)
    assert u["tutorial_status"] == "completed" and u["resources"] == ORIGINAL
    assert "tutorial_state" not in u and not u.get("tutorial_grants")


async def test_parallel_steps_and_stale_requests_never_touch_live_stock(lab):
    db, api = lab
    await reach(api, "explain_idle")
    for action, payload in [
        ("advance", {"step_id": "explain_idle"}),
        ("advance", {"step_id": "go_trading_buy"}),
        ("buy-lot", {"amount": 5}),
        ("advance", {"step_id": "go_trading_my"}),
        ("create-lot", {"resource_type": "neuro_core", "amount": 4}),
    ]:
        out = await asyncio.gather(*(api.post(f"{BASE}/{action}", json=payload) for _ in range(20)))
        assert sum(r.status_code == 200 for r in out) == 1, action
        assert {r.status_code for r in out} <= {200, 400, 409}
    assert (await status(api))["state"]["granted_resources"] == {"biomass": 50, "neuro_core": 1}
    await asyncio.gather(post(api, "abandon"),
                         api.post(f"{BASE}/advance", json={"step_id": "observe_listing"}))
    u = await player(db)
    assert "tutorial_state" not in u and "tutorial_current_step" not in u
    assert u["resources"] == ORIGINAL


async def test_parallel_finish_and_timeout_create_one_durable_receipt(lab):
    db, api = lab
    await reach(api, "finish")
    old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    await db.users.update_one({"id": UID}, {"$set": {"tutorial_started_at": old}})
    results = await asyncio.gather(
        *(post(api, "finish", t3_choice="neuro_core" if i % 2 else "luck_chip") for i in range(20)),
        *(auto_complete_expired_tutorials(db) for _ in range(5)),
        *(db.users.update_one({"id": UID}, {"$inc": {"resources.energy": 1}}) for _ in range(20)),
    )
    assert sum(bool(item.get("t3_reward")) for item in results[:20]) + sum(results[20:25]) == 1
    u = await player(db)
    grant = u["tutorial_grants"][f"v{u['tutorial_version']}"]["starter_t3"]
    assert (grant["user_id"], grant["tutorial_version"], grant["reward_id"]) == (UID, 3, "starter_t3")
    assert grant["resource"] == u["tutorial_t3_reward_choice"]
    assert u["resources"] == {**ORIGINAL, "energy": 111, f"{grant['resource']}_tutorial": 1}
    assert await auto_complete_expired_tutorials(db) == 0
    assert (await post(api, "start"))["already_completed"]


async def test_disabled_or_quest_cohort_cannot_call_the_reward_picker(lab, monkeypatch):
    db, api = lab
    monkeypatch.setenv("TUTORIAL_ENABLED", "0")
    assert (await post(api, "start"))["disabled"]
    assert (await post(api, "mark-skipped", t3_choice="neuro_core"))["disabled"]
    monkeypatch.setenv("TUTORIAL_ENABLED", "1")
    await db.users.update_one({"id": UID}, {"$set": {"onboarding_group": "quests"}})
    assert (await post(api, "start"))["disabled"]
    assert (await post(api, "mark-skipped", t3_choice="neuro_core"))["disabled"]
    assert (await player(db))["resources"] == ORIGINAL


@pytest.mark.parametrize("exit_action", ["abandon", "mark-skipped"])
async def test_two_stage_picker_keeps_skip_parity_and_one_gift(lab, exit_action):
    db, api = lab
    if exit_action == "abandon":
        await reach(api, "create_lot")
    await post(api, exit_action)
    assert (await player(db))["resources"] == ORIGINAL
    responses = await asyncio.gather(*(post(api, "mark-skipped", t3_choice="luck_chip") for _ in range(20)))
    assert sum(r["t3_reward"] == "luck_chip" for r in responses) == 1
    assert (await player(db))["resources"] == {**ORIGINAL, "luck_chip_tutorial": 1}
    assert (await post(api, "start"))["already_completed"]


async def test_cannot_bypass_steps_or_pay_with_own_inventory(lab):
    db, api = lab
    state = await reach(api, "fake_buy_plot")
    p = state["state"]["tutorial_plot"]
    assert (await api.post(f"{BASE}/fake-buy-plot", json={"x": p["x"] + 1, "y": p["y"]})).status_code == 400
    assert (await api.post(f"{BASE}/advance", json={"step_id": "fake_buy_plot"})).status_code == 400
    assert (await api.post(f"{BASE}/fake-grant-resource", json={"amount": 500})).status_code == 410
    await reach(api, "buy_lot")
    assert (await api.post(f"{BASE}/advance", json={"step_id": "buy_lot"})).status_code == 400
    for amount in [0, 1, 6, 100000]:
        assert (await api.post(f"{BASE}/buy-lot", json={"amount": amount})).status_code == 422
    await post(api, "buy-lot", amount=2)
    await reach(api, "create_lot")
    for body in [{"resource_type": "energy", "amount": 1}, {"amount": 2},
                 {"amount": 1, "price_per_unit": "NaN"}, {"amount": 1, "price_per_unit": 0}]:
        assert (await api.post(f"{BASE}/create-lot", json=body)).status_code in (400, 409, 422)
    await post(api, "create-lot", amount=1)
    assert (await player(db))["resources"] == ORIGINAL


async def test_legacy_mixed_grants_never_rewind_or_guess_ownership(lab):
    db, api = lab
    await db.users.update_one({"id": UID}, {"$set": {
        "tutorial_active": True, "tutorial_completed": False, "tutorial_bonus_ton": 50,
        "tutorial_snapshot": {"resources": {"biomass": 1000}, "balance_ton": 99, "xp": 1},
        "tutorial_state": {"granted_resources": {"biomass": 50, "neuro_core": 5}, "fake_lot_id": "fake"},
    }})
    await db.market_listings.insert_many([
        {"id": "fake", "seller_id": UID, "tutorial": True, "resource_type": "neuro_core", "amount": 4},
        {"id": "seed", "tutorial_seed_for": UID, "tutorial": True},
        {"id": "other", "seller_id": "other", "tutorial": True},
        {"id": "real", "seller_id": UID, "tutorial": False},
    ])
    await db.businesses.insert_many([{"owner": UID, "tutorial": True}, {"owner": UID}])
    await db.transactions.insert_many([{"user_id": UID, "tutorial": True}, {"user_id": "other", "tutorial": True}])
    assert (await status(api))["inventory_review_required"]
    assert (await post(api, "start"))["already_completed"]
    u = await player(db)
    assert u["resources"] == ORIGINAL and u["xp"] == 27 and u["balance_ton"] == 3.5
    assert "tutorial_snapshot" not in u and "tutorial_state" not in u
    assert u["tutorial_legacy_review"]["listed"]["amount"] == 4
    assert set(await db.market_listings.distinct("id")) == {"real", "other"}
    assert await db.businesses.count_documents({}) == 1
    assert await db.transactions.distinct("user_id") == ["other"]
    assert (await api.post("/api/market/order")).status_code == 409
    assert (await api.get("/api/market/listings")).status_code == 200


async def test_legacy_completed_and_preclaimed_users_cannot_restart(lab):
    db, api = lab
    for fields in [{"tutorial_completed": True}, {"tutorial_completed": False, "tutorial_t3_reward_granted": True}]:
        await db.users.update_one({"id": UID}, {"$set": fields, "$unset": {"tutorial_status": ""}})
        assert (await post(api, "start"))["already_completed"]
        await post(api, "reset")
        await post(api, "mark-skipped", t3_choice="neuro_core")
        assert (await player(db))["resources"] == ORIGINAL


async def test_external_quest_grant_cannot_be_duplicated_or_restored(lab):
    db, api = lab
    await reach(api, "finish")
    # Simulate the shared atomic reward claim of guide.py or quests.py.
    await db.users.update_one({"id": UID}, {"$set": {
        "tutorial_t3_reward_granted": True, "tutorial_t3_reward_choice": "gold_bill",
    }})
    assert (await post(api, "finish", t3_choice="neuro_core"))["t3_reward"] is None
    assert (await player(db))["resources"] == ORIGINAL


async def test_guard_does_not_authorize_an_unchecked_write(lab, monkeypatch):
    _, api = lab
    async def unavailable(*_args, **_kwargs):
        raise ConnectionError
    monkeypatch.setattr("tutorial_guard.find_user_by_sub", unavailable)
    assert (await api.post("/api/market/buy")).status_code == 503
    assert (await api.get("/api/market/listings")).status_code == 200


async def test_tutorial_uses_current_city_slots_and_never_reserves_land(lab):
    db, api = lab
    from city_island import build_city_island
    city = build_city_island()
    slots = [c for c in city["cells"] if c.get("pre_business") == "helios"]
    cx, cy = city["width"] // 2, city["height"] // 2
    slots.sort(key=lambda c: abs(c["x"] - cx) + abs(c["y"] - cy))
    await db.islands.insert_one(city)
    for table, slot in [(db.plots, slots[0]), (db.businesses, slots[1])]:
        await table.insert_one({"island_id": "ton_island", "owner": "other", "x": slot["x"], "y": slot["y"]})
    state = await reach(api, "explain_idle")
    selected = state["state"]["tutorial_plot"]
    assert (selected["x"], selected["y"]) == (slots[2]["x"], slots[2]["y"])
    assert state["state"]["fake_business"]["work_status"] == "idle"
    await post(api, "advance", step_id="explain_idle")
    assert (await status(api))["state"]["fake_business"]["production"]["production"] > 0
    await post(api, "abandon")
    assert await db.businesses.count_documents({}) == await db.plots.count_documents({}) == 1
