"""The map opens by itself: 60 lots at a time at 95% taken, tier 1 → 2 → 3, evenly, and the admins are told."""
import asyncio
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import city_waves as cw  # noqa: E402
from city_island import build_city_island  # noqa: E402
from core.ttl_cache import invalidate  # noqa: E402


@pytest.fixture
def told(monkeypatch):
    sent = []

    async def tell(db, title, text):
        sent.append((title, text))
    monkeypatch.setattr(cw, "tell", tell)
    return sent


async def city(**presale):
    invalidate("")
    db = AsyncMongoMockClient()["waves"]
    await db.islands.insert_one(build_city_island())
    if presale:
        await db.admin_settings.insert_one({"type": "presale", "map_id": "ton_island", **presale})
    return db


async def on_sale(db):
    return (await db.admin_settings.find_one({"type": "presale"}) or {}).get("selected_plots") or []


async def sell(db, plots):
    await db.plots.insert_many([{"island_id": "ton_island", "x": p["x"], "y": p["y"], "owner": f"u{p['x']}_{p['y']}"}
                                for p in plots])


def tiers(plots):
    from map_config import CITY_BUSINESSES
    return Counter(CITY_BUSINESSES[p["business_type"]]["tier"] for p in plots)


def spread(values, keys):
    c = Counter(values)
    return max(c[k] for k in keys) - min(c[k] for k in keys)


def test_the_whole_map_opens_in_order_and_ends(told):
    async def go():
        db = await city(active=True, selected_plots=[])
        seen, sizes = [], []
        while True:
            opened = (await cw.check(db))["opened"]
            plots = await on_sale(db)
            if not opened:
                break
            wave = plots[len(seen):]
            assert len(wave) == opened
            sizes.append((len(wave), dict(tiers(wave))))
            # an equal number of every business and every district on sale, for as long as there is a choice
            if tiers(wave) == {1: 60}:
                assert spread([p["business_type"] for p in plots], {p["business_type"] for p in plots}) <= 1
                assert spread([p["district"] for p in plots], {1, 2, 3, 4}) <= 1
            seen = plots
            # one sale below the line opens nothing, the next one opens the wave
            free = [p for p in plots if not await db.plots.find_one({"x": p["x"], "y": p["y"]})]
            need = -(-len(plots) * 95 // 100) - (len(plots) - len(free))
            await sell(db, free[:need - 1])
            assert (await cw.check(db))["opened"] == 0
            await sell(db, free[need - 1:need])
        assert [n for n, _ in sizes] == [60] * 7 + [58]
        assert sizes[5][1] == {1: 60} and sizes[6][1] == {1: 37, 2: 23} and sizes[7][1] == {2: 33, 3: 25}
        assert len({(p["x"], p["y"]) for p in seen}) == 478
        assert [t for t, _ in told] == ["Открыты бизнесы второго эшелона", "Открыты бизнесы третьего эшелона"]
        assert "Открыто: 23, свободно: 23" in told[0][1]
        # the last lots are bought: told once
        owned = {(p["x"], p["y"]) async for p in db.plots.find({})}
        await sell(db, [p for p in seen if (p["x"], p["y"]) not in owned])
        for _ in range(3):
            await cw.check(db)
        assert told[2:] == [("Карта заполнена", "Заняты все участки карты: 478 из 478. Свободных мест больше нет.")]
        # a lease ends and the lot is taken again the same day: not news
        await db.plots.delete_one({})
        await cw.check(db)
        await sell(db, [p for p in seen if not await db.plots.find_one({"x": p["x"], "y": p["y"]})])
        await cw.check(db)
        assert len(told) == 3
    asyncio.run(go())


def test_the_admins_own_list_is_evened_out_and_kept(told):
    async def go():
        cells = build_city_island()["cells"]
        mine = [c for c in cells if c["pre_business"] == "helios" and c["district"] == 1][:10]
        rows = [{"x": c["x"], "y": c["y"], "business_type": "helios", "district": 1} for c in mine]
        db = await city(active=True, selected_plots=rows, updated_at="before")
        await sell(db, rows)
        assert (await cw.check(db))["opened"] == 60
        plots = await on_sale(db)
        assert plots[:10] == rows and len(plots) == 70
        kinds = Counter(p["business_type"] for p in plots)
        assert len(kinds) == 7 and max(kinds.values()) - min(kinds.values()) <= 1
        assert spread([p["district"] for p in plots], {1, 2, 3, 4}) <= 1
    asyncio.run(go())


@pytest.mark.parametrize("why", ["no sale", "countdown", "off", "not full"])
def test_nothing_opens_by_itself_when_it_should_not(told, why):
    async def go():
        later = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        db = await city(active=why != "no sale", selected_plots=[], **({"opens_at": later} if why == "countdown" else {}))
        if why == "off":
            await db.admin_settings.insert_one({"type": "city_waves", "enabled": False})
        if why == "not full":
            await cw.check(db)
        assert (await cw.check(db))["opened"] == 0 and not told
    asyncio.run(go())


def test_closed_district_is_skipped_and_a_later_tier_is_waited_for(told):
    async def go():
        db = await city(active=True, selected_plots=[])
        later = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
        await db.admin_settings.insert_many([{"type": "city_districts", "unlocked": {"2": False}},
                                             {"type": "trading_schedule", "zones": {"center": later}}])   # tier 2
        for _ in range(12):
            await cw.check(db)
            owned = {(p["x"], p["y"]) async for p in db.plots.find({})}
            fresh = [p for p in await on_sale(db) if (p["x"], p["y"]) not in owned]
            if fresh:
                await sell(db, fresh)
        plots = await on_sale(db)
        assert {p["district"] for p in plots} == {1, 3, 4} and set(tiers(plots)) == {1}
        # the date has come: tier 2 opens, tier 3 follows
        await db.admin_settings.delete_one({"type": "trading_schedule"})
        await cw.check(db)
        assert tiers(await on_sale(db))[2] == 42
    asyncio.run(go())


def test_two_workers_open_one_wave(told):
    async def go():
        db = await city(active=True, selected_plots=[])
        state = [await cw.survey(db) for _ in range(5)]
        opened = [await cw._open_wave(db, s, "auto") for s in state]
        assert sum(bool(w) for w in opened) == 1 and len(await on_sale(db)) == 60
    asyncio.run(go())


def test_admin_starts_a_new_map_with_one_button(told):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    db = asyncio.run(city())
    app = FastAPI()
    app.include_router(cw.create_city_waves_router(db, lambda: None))
    with TestClient(app) as http:
        v = http.get("/api/admin/city/waves").json()
        assert (v["active"], v["open"], v["total"], v["closed"]) == (False, 0, 478, 478)
        v = http.post("/api/admin/city/waves/open").json()
        assert (v["active"], v["open"], v["taken"], v["left_to_next"]) == (True, 60, 0, 57)
        assert v["tiers"][0] == {"tier": 1, "total": 397, "open": 60, "taken": 0} and v["log"][0]["lots"] == 60
        for _ in range(7):
            assert http.post("/api/admin/city/waves/open").status_code == 200
        assert http.post("/api/admin/city/waves/open").status_code == 409
        assert http.put("/api/admin/city/waves", json={"enabled": "no"}).status_code == 400
        assert http.put("/api/admin/city/waves", json={"enabled": False}).json()["enabled"] is False
    assert len(told) == 2


def test_every_admin_is_told(monkeypatch):
    import core.notify
    got = []

    async def notify(db, user, title, text, **_):
        got.append(user["id"])
    monkeypatch.setattr(core.notify, "notify_user", notify)

    async def go():
        db = await city()
        await db.users.insert_many([{"id": "a", "is_admin": True}, {"id": "b", "role": "ADMIN"}, {"id": "c"}])
        await cw.tell(db, "t", "x")
    asyncio.run(go())
    assert got == ["a", "b"]


def test_opening_by_hand_keeps_the_countdown(told):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    later = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    db = asyncio.run(city(active=True, opens_at=later, selected_plots=[]))
    app = FastAPI()
    app.include_router(cw.create_city_waves_router(db, lambda: None))
    with TestClient(app) as http:
        v = http.post("/api/admin/city/waves/open").json()
    assert v["waiting"] and v["open"] == 60
    assert asyncio.run(db.admin_settings.find_one({"type": "presale"}))["opens_at"] == later
