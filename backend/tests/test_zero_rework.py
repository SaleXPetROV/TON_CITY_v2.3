"""C7 – real HTTP routes via in-process ASGI, plus the production and expiry jobs."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import re
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from mongomock_motor import AsyncMongoMockClient
from motor.motor_asyncio import AsyncIOMotorClient

import business_config as bc
from core.dependencies import get_current_user
from core.models import User
from routes.guide import create_guide_router
from routes.ton_island import create_ton_island_router
from ton_island import CITY_BUSINESSES
import zero_business as zb
import zero_lease as lease

pytestmark = pytest.mark.asyncio
UID = "new-player"
STOCK = {"biomass": 4, "energy": 9}
TRIAL = "/api/island/buy/1/1?purchase_mode=trial"
BUILD = "/api/island/build/5/1"


@pytest_asyncio.fixture
async def lab(monkeypatch):
    url = os.getenv("GRAM_TEST_MONGO")
    if url:
        if not re.fullmatch(r"mongodb://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?/?", url):
            pytest.fail("GRAM_TEST_MONGO must be a loopback-only test server with no database or credentials")
        mongo = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000, directConnection=True)
    else:
        mongo = AsyncMongoMockClient()
    db = mongo[f"test_gram_zero_{uuid4().hex}"]

    async def no_external_notification(*args, **kwargs):
        return None

    monkeypatch.setattr("core.notify.notify_user", no_external_notification)
    try:
        await db.users.insert_one({"id": UID, "username": "student", "is_admin": True, "resources": dict(STOCK),
                                   "balance_ton": 800.0, "bonus_balance": 3.0})
        cells = []
        for x, name in enumerate(("helios", "chip_factory", "validator", "scrap_yard"), 1):
            price = CITY_BUSINESSES[name]["price_ton"]
            cells.append({"x": x, "y": 1, "zone": "core", "district": 1, "slot_id": x, "pre_business": name,
                          "price_ton": price, "price_city": price * 1000})
            await db.plots.insert_one({"id": f"slot-{x}", "island_id": "ton_island", "owner": None,
                                       "city_slot_id": x, "x": x, "y": 1})
        await db.islands.insert_one({"id": "ton_island", "cells": cells})
        await db.plots.insert_one({"id": "mine", "island_id": "ton_island", "owner": UID,
                                   "x": 5, "y": 1, "is_empty": True})
        app = FastAPI()
        app.include_router(create_ton_island_router(db))
        app.include_router(create_guide_router(db))
        app.dependency_overrides[get_current_user] = lambda: User(id=UID)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            yield db, api
    finally:
        await mongo.drop_database(db.name)
        mongo.close()


async def player(db):
    return await db.users.find_one({"id": UID})


async def test_old_t3_issuer_cannot_mint_or_confiscate_personal_bonus(lab):
    db, _ = lab
    business = {"id": "old", "owner": UID, "business_type": "validator", "level": 0, "is_zero_business": True}
    await db.businesses.insert_one(dict(business))
    await zb.grant_zero_consumption(db, UID, "validator", business_id="old")
    after = await player(db)
    assert after["bonus_balance"] == 3 and after["resources"] == STOCK
    assert not (await db.businesses.find_one({"id": "old"})).get("lease_ton_bonus")
    business["lease_ton_bonus"] = 5
    assert await zb.clawback_lease_bonus(db, UID, business) == 0
    assert (await player(db))["bonus_balance"] == 3
    assert (await player(db))["zero_trial_review"]["business_id"] == "old"


@pytest.mark.parametrize("path,data", [
    ("/api/island/buy/2/1?purchase_mode=trial", {}),
    ("/api/island/buy/3/1?purchase_mode=trial", {}),
    (BUILD, {"business_type": "chip_factory", "purchase_mode": "trial"}),
    ("/api/island/buy/3/1", {}),
])
async def test_no_free_paid_tiers_and_no_silent_charge(lab, path, data):
    db, api = lab
    before = await player(db)
    response = await api.post(path, json=data)
    assert response.status_code == 409, response.text
    assert await player(db) == before
    for collection in ("businesses", "transactions", "land_listings"):
        assert not await db[collection].count_documents({})


async def test_guide_batch_cannot_pay_for_l0(lab):
    db, api = lab
    await db.businesses.insert_one({"id": "b", "owner": UID, "business_type": "helios",
                                    "level": 0, "is_zero_business": True})
    response = await api.post("/api/guide/trial-batch")
    assert response.status_code == 200 and response.json()["units"] == 0
    assert (await player(db))["resources"] == STOCK
    assert not (await player(db)).get("guide", {}).get("trial_batch_at")


async def test_level0_produces_like_level1_from_the_players_stock(lab, monkeypatch):
    db, _ = lab
    import background_tasks as bt
    monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
    monkeypatch.setattr(bt, "TELEGRAM_ENABLED", False)
    monkeypatch.setattr("smart_notify.send_bg", lambda *args, **kwargs: None)
    now = datetime.now(timezone.utc)
    await db.businesses.insert_one({"id": "old", "owner": UID, "level": 0, "business_type": "helios",
                                    "last_tick": (now - timedelta(minutes=1)).isoformat(),
                                    "shift_ends_at": (now + timedelta(hours=5)).isoformat()})
    result = await bt.economic_tick(now=now)
    # owner's rule: a level-0 business produces into the warehouse like a level-1 one, from the player's inputs
    assert result["total_production"].get("energy", 0) > 0 and result["total_consumption"].get("biomass", 0) > 0
    stock = (await player(db))["resources"]
    assert stock["energy"] > STOCK["energy"] and stock["biomass"] < STOCK["biomass"]

@pytest.mark.parametrize("owned", [True, False])
async def test_trial_once_private_batch_and_expiry(lab, monkeypatch, owned):
    db, api = lab
    import background_tasks as bt
    monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
    monkeypatch.setattr(bt, "TELEGRAM_ENABLED", False)
    monkeypatch.setattr("smart_notify.send_bg", lambda *args, **kwargs: None)
    await db.users.update_one({"id": UID}, {"$set": {"is_admin": False}})   # a player: the lease is once per account
    monkeypatch.setattr("presale_gate.presale_allows", _open_presale)       # (an admin bypasses the presale)
    path = BUILD if owned else TRIAL
    data = {"business_type": "helios", "purchase_mode": "trial"}
    res = await api.post(path, json=data)
    assert res.status_code == 200, res.text
    assert (await api.post(path, json=data)).status_code >= 400
    b = await db.businesses.find_one({"owner": UID})
    kit = bc.get_consumption_breakdown("helios", 1)              # the one-day starter kit, on the warehouse
    assert b["zero_trial"]["initial_inputs"] == kit
    granted = {k: STOCK.get(k, 0) + kit.get(k, 0) for k in set(STOCK) | set(kit)}
    assert (await player(db))["resources"] == granted
    assert (await db.transactions.find_one({}))["type"] == "zero_trial"
    assert await db.land_listings.count_documents({"status": "active"}) == 1
    assert (await player(db))["balance_ton"] == 800
    assert not await zb.grant_zero_consumption(db, UID, "helios", b["id"])
    now = datetime.now(timezone.utc)
    await db.businesses.update_one({"id": b["id"]}, {"$set": {
        "shift_ends_at": (now + timedelta(hours=5)).isoformat(), "last_tick": now.isoformat()}})
    await bt.economic_tick(now=now + timedelta(minutes=2))
    b = await db.businesses.find_one({"id": b["id"]})
    stock = (await player(db))["resources"]
    assert stock["energy"] > granted["energy"] and stock["biomass"] < granted["biomass"]
    assert b["produced_total"]["energy"] > 0
    await db.market_listings.insert_one({"seller_id": UID, "resource_type": "energy", "status": "active", "amount": 9})
    past = (now - timedelta(hours=1)).isoformat()
    await db.businesses.update_one({"id": b["id"]}, {"$set": {"expires_at": past}})
    b["expires_at"] = past
    await lease._expire_zero_business(db, b)
    await lease._expire_zero_business(db, b)
    assert not await db.businesses.count_documents({})
    assert not await db.land_listings.count_documents({})
    # owner's rule (20 Dec 2026): the lease takes the player's lots off the market and the goods off the warehouse
    assert await db.market_listings.count_documents({"status": "active"}) == 0
    assert not (await player(db))["resources"]
    assert (await player(db))["bonus_balance"] == 3
    assert (await db.plots.find_one({"id": "mine"}))["is_empty"]
    assert (await api.post("/api/island/buy/4/1?purchase_mode=trial")).status_code == 409


async def test_admin_takes_the_free_lease_again(lab, monkeypatch):
    """The owner's rule: no limit on how many times the admin leases (one lease running at a time)."""
    db, api = lab
    monkeypatch.setattr("smart_notify.send_bg", lambda *args, **kwargs: None)
    for round_ in (1, 2):
        res = await api.post(TRIAL)
        assert res.status_code == 200, res.text
        assert (await api.post("/api/island/buy/4/1?purchase_mode=trial")).status_code in (409, 423)   # one at a time
        b = await db.businesses.find_one({"owner": UID})
        assert b["zero_trial"]["initial_inputs"] == bc.get_consumption_breakdown(b["business_type"], 1)   # a new kit
        b["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        await db.businesses.update_one({"id": b["id"]}, {"$set": {"expires_at": b["expires_at"]}})
        await lease._expire_zero_business(db, b)
        assert not await db.businesses.count_documents({})
    assert await db.transactions.count_documents({"type": "zero_trial"}) == 2     # each lease has its own receipt
    claim = (await player(db))["zero_trial_claim"]
    assert claim["status"] != "active"
    # a player with the same history gets nothing more
    await db.users.update_one({"id": UID}, {"$set": {"is_admin": False}})
    monkeypatch.setattr("presale_gate.presale_allows", _open_presale)
    assert (await api.post(TRIAL)).status_code == 409


async def _open_presale(*args, **kwargs):
    return True, ""


async def test_concurrent_trial_one_grant(lab):
    db, api = lab
    responses = await asyncio.gather(*(api.post(f"/api/island/buy/{1 if i%2 else 4}/1?purchase_mode=trial") for i in range(20)))
    assert sum(r.status_code == 200 for r in responses) == 1
    for collection in ("businesses", "transactions", "land_listings"):
        assert await db[collection].count_documents({}) == 1
    kit = bc.get_consumption_breakdown((await db.businesses.find_one({}))["business_type"], 1)
    assert (await player(db))["resources"] == {k: STOCK.get(k, 0) + kit.get(k, 0) for k in set(STOCK) | set(kit)}

async def test_trial_is_not_a_qualified_referral(lab):
    db, api = lab
    import promo_service
    from routes.partner_programs import land_purchase_count
    response = await api.post(TRIAL)
    assert response.status_code == 200
    assert await land_purchase_count(db, UID) == 0
    await db.users.update_one({"id": UID}, {"$addToSet": {"plots_owned": "paid"}})
    for real in (0, 5):
        await db.transactions.insert_one({"type": "land_purchase", "user_id":UID, "from_real":real,
                                          "status":"completed", "amount_ton":-5, "amount_city":-5000})
    # Neither a plot string nor an unverified legacy receipt is evidence of a paid referral.
    assert await land_purchase_count(db, UID) == 0
    assert (await promo_service.compute_user_referral_stats(db, UID))["active"] == 0
