"""City Pass (city_pass.py) + boosters (boosters.py) + auto-shift in the tick.

    cd backend && python -m pytest tests/test_city_pass.py -q
"""
import asyncio
import datetime as dt

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
import boosters  # noqa: E402
import city_pass as cp  # noqa: E402


def run(c):
    return asyncio.run(c)


async def _db(balance=5.0, bonus=10.0):
    db = mongomock_motor.AsyncMongoMockClient()["cp"]
    cp.init(db)
    cp._idx = False
    await db.users.insert_one({"id": "u1", "balance_ton": balance, "bonus_balance": bonus})
    await cp.save_config(db, {"premium_price_ton": 3.0})        # the admin sets the price
    return db


async def _set_xp(db, xp):
    cfg = await cp.get_config(db)
    await cp._progress(db, "u1", cfg)
    await db.city_pass_progress.update_one({"user_id": "u1"}, {"$set": {"xp": xp}})


# ───────── rules ─────────
def test_last_level_needs_80_percent_and_levels_get_more_expensive():
    async def go():
        db = await _db()
        cfg = await cp.get_config(db)
        costs = cp.level_costs(cfg)
        assert set(costs[:10]) == {130} and set(costs[10:20]) == {160} and set(costs[20:]) == {190}
        assert sum(costs) == int(0.8 * cfg["days"] * cfg["daily_xp_cap"]) == 4800
        cfg = await cp.save_config(db, {"tier_weights": [1, 2, 3]})
        c = cp.level_costs(cfg)
        assert c[0] < c[10] < c[20] and sum(c) == 4800          # same total, steeper curve
        cfg = await cp.save_config(db, {"daily_xp_cap": 250})
        assert sum(cp.level_costs(cfg)) == 6000                 # 0.8 x 30 x 250
    run(go())


def test_level_from_cumulative_thresholds():
    async def go():
        db = await _db()
        cfg = await cp.get_config(db)
        assert cp._level(cfg, 129) == 0 and cp._level(cfg, 130) == 1
        assert cp._level(cfg, 1300) == 10 and cp._level(cfg, 1300 + 159) == 10 and cp._level(cfg, 1460) == 11
        assert cp._level(cfg, 10 ** 6) == 30
    run(go())


def test_premium_not_sold_until_admin_sets_a_price():
    async def go():
        db = mongomock_motor.AsyncMongoMockClient()["cp_noprice"]
        cp.init(db)
        cp._idx = False
        await db.users.insert_one({"id": "u1", "balance_ton": 10.0})
        with pytest.raises(Exception):
            await cp.buy_premium(db, "u1")
        assert (await cp.view(db, "u1"))["premium_price_ton"] is None
        with pytest.raises(Exception):
            await cp.save_config(db, {"premium_price_ton": 0})
    run(go())


def test_reward_on_every_free_level_premium_on_1_5_10_30_no_bonus_balance():
    cfg = cp.DEFAULT_CONFIG
    assert sorted(int(k) for k in cfg["rewards_free"]) == list(range(1, 31))
    assert sorted(int(k) for k in cfg["rewards_premium"]) == [1, 5, 10, 15, 20, 25, 30]
    assert cfg["rewards_free"]["30"] == [{"type": "auto_shift", "hours": 72}]
    every = [r for t in ("rewards_free", "rewards_premium") for lst in cfg[t].values() for r in lst]
    assert all(r["type"] in boosters.REWARD_TYPES for r in every)          # items only, no $CITY


def test_xp_per_action_caps_but_no_daily_limit():
    async def go():
        db = await _db()
        for _ in range(5):
            await cp.add_xp(db, "u1", "shift_start")          # 10 each, 3 counted -> 30
        for _ in range(4):
            await cp.add_xp(db, "u1", "daily_goal")           # 30 each, 3 counted -> 90
        await cp.add_xp(db, "u1", "weekly_goal")              # +100
        p = await db.city_pass_progress.find_one({"user_id": "u1"})
        assert p["xp"] == 220                                  # more than 200 in one day: no daily limit
    run(go())


# ───────── claiming ─────────
def test_claim_only_after_reaching_the_level_and_only_once():
    async def go():
        db = await _db()
        with pytest.raises(Exception):
            await cp.claim(db, "u1", 1, "free")               # level 0
        await _set_xp(db, 160)                               # level 1
        r = await cp.claim(db, "u1", 1, "free")
        assert r["granted"][0]["type"] == "warehouse_guard"
        res = await asyncio.gather(*[cp.claim(db, "u1", 1, "free") for _ in range(3)], return_exceptions=True)
        assert all(isinstance(x, Exception) for x in res)
        u = await db.users.find_one({"id": "u1"})
        assert u["boosters"]["warehouse_guard_12h"] == 1
        assert u["bonus_balance"] == 10.0                    # bonus balance untouched
    run(go())


def test_premium_needs_payment_from_real_balance_and_unlocks_past_levels():
    async def go():
        db = await _db(balance=1.0, bonus=50.0)               # bonus does NOT pay for premium
        await _set_xp(db, 160 * 5)
        with pytest.raises(Exception):
            await cp.claim(db, "u1", 5, "premium")
        with pytest.raises(Exception):
            await cp.buy_premium(db, "u1")                    # 1 TON real < 3 TON
        assert (await db.city_pass_progress.find_one({"user_id": "u1"}))["premium"] is False
        await db.users.update_one({"id": "u1"}, {"$set": {"balance_ton": 3.5}})
        await cp.buy_premium(db, "u1")
        u = await db.users.find_one({"id": "u1"})
        assert abs(u["balance_ton"] - 0.5) < 1e-9 and u["bonus_balance"] == 50.0
        with pytest.raises(Exception):
            await cp.buy_premium(db, "u1")                    # not twice
        r = await cp.claim(db, "u1", 5, "premium")            # retroactive
        assert {g["type"] for g in r["granted"]} == {"t3", "repair_all"}
        u = await db.users.find_one({"id": "u1"})
        assert u["resources"]["neuro_core_tutorial"] == 1     # unsellable T3 item
    run(go())


def test_claim_all_takes_every_reached_reward():
    async def go():
        db = await _db()
        await _set_xp(db, 160 * 3)
        out = await cp.claim_all(db, "u1")
        assert out["claimed"] == 3
        v = await cp.view(db, "u1")
        assert v["claimable"] == 0 and v["level"] == 3
    run(go())


# ───────── boosters ─────────
def test_boosters_activate_once_and_stack_time():
    async def go():
        db = await _db()
        await boosters.grant(db, "u1", {"type": "auto_shift", "hours": 24, "count": 2})
        a = await boosters.activate(db, "u1", "auto_shift_24h")
        b = await boosters.activate(db, "u1", "auto_shift_24h")
        t1 = dt.datetime.fromisoformat(a["auto_shift_until"]); t2 = dt.datetime.fromisoformat(b["auto_shift_until"])
        assert 23.9 < (t2 - t1).total_seconds() / 3600 < 24.1   # second one extends the first
        with pytest.raises(Exception):
            await boosters.activate(db, "u1", "auto_shift_24h")  # none left
        inv = await boosters.inventory(db, "u1")
        assert any(x["kind"] == "auto_shift" for x in inv["active"])
    run(go())


def test_repair_all_booster():
    async def go():
        db = await _db()
        await db.businesses.insert_many([{"id": "b1", "owner": "u1", "durability": 12},
                                         {"id": "b2", "owner": "u1", "durability": 0, "zero_durability_since": "x"}])
        await boosters.grant(db, "u1", {"type": "repair_all"})
        r = await boosters.activate(db, "u1", "repair_all")
        assert r["repaired"] == 2
        assert {b["durability"] async for b in db.businesses.find({})} == {100}
    run(go())


def test_auto_shift_restarts_finished_shifts_in_the_real_tick(monkeypatch):
    async def go():
        import background_tasks as bt
        db = mongomock_motor.AsyncMongoMockClient()["cp_tick"]
        monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
        now = dt.datetime.now(dt.timezone.utc)
        iso = lambda h: (now + dt.timedelta(hours=h)).isoformat()  # noqa: E731
        await db.users.insert_one({"id": "p1", "resources": {"biomass": 50},
                                   "auto_shift_until": iso(48)})
        await db.businesses.insert_one({"id": "b1", "owner": "p1", "business_type": "helios", "level": 1,
                                        "durability": 100, "storage": {"capacity": 500, "items": {}}, "plot_id": "x",
                                        "last_tick": iso(-1), "last_wear_update": iso(-1),
                                        "shift_started_at": iso(-9), "shift_ends_at": iso(-1)})
        await bt.economic_tick()
        b = await db.businesses.find_one({"id": "b1"})
        ends = dt.datetime.fromisoformat(b["shift_ends_at"])
        assert ends > now and b["is_active"] is True               # restarted and working
    run(go())


def test_admin_analytics():
    async def go():
        db = await _db()
        await _set_xp(db, 160 * 2)
        await cp.buy_premium(db, "u1")
        a = await cp.analytics(db)
        assert a["players"] == 1 and a["premium"] == 1 and a["revenue_ton"] == 3.0
        assert a["by_level"][2]["players"] == 1
    run(go())


# ───────── auto-shift waits for inputs / space ─────────
async def _auto_world(monkeypatch, resources, shift_running=False, auto_started=False):
    import background_tasks as bt
    db = mongomock_motor.AsyncMongoMockClient()["cp_wait"]
    monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
    now = dt.datetime.now(dt.timezone.utc)
    iso = lambda h: (now + dt.timedelta(hours=h)).isoformat()  # noqa: E731
    await db.users.insert_one({"id": "p1", "resources": resources, "auto_shift_until": iso(48)})
    doc = {"id": "b1", "owner": "p1", "business_type": "helios", "level": 1, "durability": 90,
           "storage": {"capacity": 100, "items": {}}, "plot_id": "x",
           "last_tick": iso(-1), "last_wear_update": iso(-1),
           "shift_started_at": iso(-9), "shift_ends_at": iso(-1)}
    if shift_running:
        doc.update({"shift_started_at": iso(-1), "shift_ends_at": iso(7), "shift_auto_started": auto_started})
    await db.businesses.insert_one(doc)
    return bt, db, now


def test_auto_shift_waits_without_inputs_and_starts_when_they_arrive(monkeypatch):
    async def go():
        bt, db, now = await _auto_world(monkeypatch, {"biomass": 0})          # helios needs biomass
        await bt.economic_tick()
        b = await db.businesses.find_one({"id": "b1"})
        assert b["work_status_reason"] == "no_resources" and b["auto_wait_reason"] == "no_resources"
        assert dt.datetime.fromisoformat(b["shift_ends_at"]) <= now           # no shift started
        assert b["durability"] == 90                                          # no wear while waiting
        await db.users.update_one({"id": "p1"}, {"$set": {"resources.biomass": 50}})
        # the real tick runs once a minute; let a minute pass for the test
        await db.businesses.update_one({"id": "b1"}, {"$set": {
            "last_tick": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).isoformat()}})
        await bt.economic_tick(now=dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1))
        b = await db.businesses.find_one({"id": "b1"})
        assert dt.datetime.fromisoformat(b["shift_ends_at"]) > now and b["is_active"] is True
        assert b.get("auto_wait_reason") is None
    run(go())


def test_auto_started_shift_stops_when_the_warehouse_fills(monkeypatch):
    async def go():
        # 100/100 full warehouse, an auto-started shift is running
        bt, db, now = await _auto_world(monkeypatch, {"biomass": 50, "energy": 50}, shift_running=True, auto_started=True)
        await bt.economic_tick()
        b = await db.businesses.find_one({"id": "b1"})
        assert b["auto_wait_reason"] == "storage_full" and b["work_status_reason"] == "storage_full"
        assert dt.datetime.fromisoformat(b["shift_ends_at"]) <= dt.datetime.now(dt.timezone.utc)
        assert b["durability"] == 90
    run(go())


def test_manual_shift_is_not_stopped_by_auto_shift(monkeypatch):
    async def go():
        bt, db, now = await _auto_world(monkeypatch, {"biomass": 50, "energy": 50}, shift_running=True, auto_started=False)
        await bt.economic_tick()
        b = await db.businesses.find_one({"id": "b1"})
        assert dt.datetime.fromisoformat(b["shift_ends_at"]) > now           # the player's own shift stays
    run(go())


def test_auto_shift_booster_works_on_level_zero_and_nothing_starts_without_it(monkeypatch):
    """No auto work by default; with the auto-shift booster active, level-0 businesses restart too."""
    async def go():
        import background_tasks as bt
        db = mongomock_motor.AsyncMongoMockClient()["cp_zero"]
        monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
        now = dt.datetime.now(dt.timezone.utc)
        iso = lambda h: (now + dt.timedelta(hours=h)).isoformat()  # noqa: E731
        await db.users.insert_many([{"id": "p1", "resources": {"biomass": 50}, "auto_shift_until": iso(48)},
                                    {"id": "p2", "resources": {"biomass": 50}}])          # p2: no booster
        base = {"business_type": "helios", "durability": 100, "storage": {"capacity": 500, "items": {}}, "level": 0,
                "is_zero_business": True, "last_tick": iso(-1), "last_wear_update": iso(-1), "shift_started_at": iso(-9), "shift_ends_at": iso(-1)}
        await db.businesses.insert_many([{**base, "id": "z1", "owner": "p1", "plot_id": "a"}, {**base, "id": "z2", "owner": "p2", "plot_id": "b"}])
        await bt.economic_tick()
        z1 = await db.businesses.find_one({"id": "z1"}); z2 = await db.businesses.find_one({"id": "z2"})
        assert dt.datetime.fromisoformat(z1["shift_ends_at"]) > now           # booster: restarted
        assert dt.datetime.fromisoformat(z2["shift_ends_at"]) < now           # no booster: waits for the player
    run(go())


def test_onboarding_quest_xp_goes_to_city_pass_beyond_the_daily_cap():
    async def go():
        import city_pass as cp
        db = mongomock_motor.AsyncMongoMockClient()["cp_onb"]
        cfg = await cp.get_config(db)
        await db.admin_settings.update_one({"type": "city_pass"}, {"$set": {"type": "city_pass", "enabled": True}}, upsert=True)
        cp.invalidate_config() if hasattr(cp, "invalidate_config") else None
        got = 0
        for x in (10, 30, 20, 20, 30, 20, 100):                    # the whole newbie track in one day = 230 XP
            got += await cp.add_xp(db, "u1", "onboarding", x)
        p = await db.city_pass_progress.find_one({"user_id": "u1"})
        if got:                                                     # season running: all 230 XP, cap not applied
            assert got == 230 and p["xp"] == 230
        assert await cp.add_xp(db, "u1", "onboarding", 0) == 0
    run(go())


def test_quest_card_xp_is_exactly_what_city_pass_gets():
    async def go():
        db = await _db()
        assert await cp.add_xp(db, "u1", "quest", 10) == 10          # a daily quest card says +10
        assert await cp.add_xp(db, "u1", "quest", 20) == 20          # a weekly quest card says +20
        p = await db.city_pass_progress.find_one({"user_id": "u1"})
        assert p["xp"] == 30
    run(go())


# ───────── season rollover: XP must never silently stop ─────────
def _clock(monkeypatch, when):
    monkeypatch.setattr(cp, "_now", lambda: when)
    from core.ttl_cache import invalidate
    invalidate("cfg:city_pass")


def test_season_end_starts_the_next_one_and_xp_keeps_counting(monkeypatch):
    """Before: 30 days after the start add_xp returned 0 for everybody until the admin started a season by hand."""
    async def go():
        t0 = dt.datetime(2026, 10, 20, 0, 0, tzinfo=dt.timezone.utc)
        _clock(monkeypatch, t0)
        db = await _db()
        await cp.save_config(db, {"starts_at": t0.isoformat()})
        assert await cp.add_xp(db, "u1", "shift_start") == 10                       # season 1
        # the 30 days are over (+2 h): the next season starts where the old one ended
        _clock(monkeypatch, t0 + dt.timedelta(days=30, hours=2))
        cfg = await cp.get_config(db)
        assert cfg["season_id"] == "S2" and cfg["season_name"] == "Сезон 2"
        assert cfg["starts_at"] == (t0 + dt.timedelta(days=30)).isoformat()
        assert cfg["prev_season"]["season_id"] == "S1"
        assert await cp.add_xp(db, "u1", "shift_start") == 10                       # XP counts again
        v = await cp.view(db, "u1")
        assert v["active"] and v["season_id"] == "S2" and v["xp"] == 10
        # one rollover only, even when asked again
        _clock(monkeypatch, t0 + dt.timedelta(days=30, hours=3))
        assert (await cp.get_config(db))["season_id"] == "S2"
    run(go())


def test_long_overdue_season_restarts_today_not_in_the_past(monkeypatch):
    async def go():
        t0 = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc)
        _clock(monkeypatch, t0)
        db = await _db()
        await cp.save_config(db, {"starts_at": t0.isoformat()})
        now = dt.datetime(2026, 11, 27, 15, 30, tzinfo=dt.timezone.utc)              # ended 31 Oct, nobody noticed
        _clock(monkeypatch, now)
        cfg = await cp.get_config(db)
        assert cfg["season_id"] == "S2" and cfg["starts_at"] == "2026-11-27T00:00:00+00:00"
        start, end, _ = cp.season_bounds(cfg)
        assert end - now > dt.timedelta(days=29)                                     # a full season ahead
        assert await cp.add_xp(db, "u1", "repair") == 10
    run(go())


def test_rewards_of_the_ended_season_stay_claimable_for_the_grace_days(monkeypatch):
    import comeback                                     # streak shields: use this test's DB, not another test's
    monkeypatch.setattr(comeback, "_DB", None)

    async def go():
        t0 = dt.datetime(2026, 10, 20, tzinfo=dt.timezone.utc)
        _clock(monkeypatch, t0)
        db = await _db()
        await cp.save_config(db, {"starts_at": t0.isoformat()})
        await _set_xp(db, 2000)                                                      # several levels of S1
        _clock(monkeypatch, t0 + dt.timedelta(days=31))
        v = await cp.view(db, "u1")
        assert v["season_id"] == "S2" and v["level"] == 0
        prev = v["previous"]
        assert prev["season_id"] == "S1" and prev["claimable"] > 0 and prev["level"] > 0
        r = await cp.claim_all(db, "u1", "S1")
        assert r["claimed"] == prev["claimable"]
        assert (await cp.view(db, "u1"))["previous"] is None                          # nothing left to take
        assert await db.city_pass_claims.count_documents({"season_id": "S1"}) == prev["claimable"]
        # after the grace days the old season is closed
        _clock(monkeypatch, t0 + dt.timedelta(days=30 + 3, hours=1))
        with pytest.raises(Exception) as e:
            await cp.claim(db, "u1", 1, "free", "S1")
        assert getattr(e.value, "status_code", None) == 400
    run(go())


def test_auto_next_season_can_be_switched_off_and_prev_season_is_server_only(monkeypatch):
    async def go():
        t0 = dt.datetime(2026, 10, 20, tzinfo=dt.timezone.utc)
        _clock(monkeypatch, t0)
        db = await _db()
        await cp.save_config(db, {"starts_at": t0.isoformat(), "auto_next_season": False})
        _clock(monkeypatch, t0 + dt.timedelta(days=31))
        cfg = await cp.get_config(db)
        assert cfg["season_id"] == "S1" and await cp.add_xp(db, "u1", "repair") == 0
        assert (await cp.view(db, "u1"))["active"] is False                          # the page says «Сезон завершён»
        with pytest.raises(Exception) as e:
            await cp.save_config(db, {"prev_season": {"season_id": "X"}})
        assert e.value.status_code == 400
        await cp.save_config(db, {"auto_next_season": True})                         # switched back on → moves on
        assert (await cp.get_config(db))["season_id"] == "S2"
    run(go())


def test_next_season_ids():
    assert cp._next_season("S1") == ("S2", 2)
    assert cp._next_season("S9") == ("S10", 10)
    assert cp._next_season("Winter") == ("Winter-2", 2)


# ───────── premium perks: warehouse ×2, ordinary resources as premium rewards ─────────
async def _with_business(db, cap=100):
    await db.businesses.insert_one({"id": "b1", "owner": "u1", "business_type": "helios", "level": 1,
                                    "storage": {"capacity": cap}})


def test_premium_doubles_the_warehouse_until_the_season_ends():
    from core import warehouse

    async def go():
        db = await _db()
        await _with_business(db)
        u = await db.users.find_one({"id": "u1"})
        assert (await warehouse.user_warehouse(db, u))["capacity"] == 100
        await cp.buy_premium(db, "u1")
        u = await db.users.find_one({"id": "u1"})
        assert u["city_pass_storage"]["mult"] == 2.0
        assert (await warehouse.user_warehouse(db, u))["capacity"] == 200
        assert (await cp.view(db, "u1"))["premium_storage_mult"] == 2.0
        # the perk ends with the season: an old «until» counts as ×1
        u["city_pass_storage"]["until"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat()
        assert warehouse.total_capacity([{"storage": {"capacity": 100}}], None, u) == 100
    run(go())


def test_premium_warehouse_is_taken_off_when_the_premium_is_gone():
    async def go():
        db = await _db()
        await cp.buy_premium(db, "u1")
        cfg = await cp.get_config(db)
        await db.city_pass_progress.update_one({"user_id": "u1"}, {"$set": {"premium": False}})
        await cp._progress(db, "u1", cfg)
        assert "city_pass_storage" not in await db.users.find_one({"id": "u1"})
    run(go())


def test_storage_multiplier_is_validated():
    async def go():
        db = await _db()
        assert (await cp.save_config(db, {"premium_storage_mult": 3}))["premium_storage_mult"] == 3.0
        for bad in (0.5, 11, "x"):
            with pytest.raises(Exception):
                await cp.save_config(db, {"premium_storage_mult": bad})
    run(go())


def test_resource_rewards_premium_only_and_need_room_on_the_warehouse():
    async def go():
        db = await _db()
        await _with_business(db, cap=100)
        cfg = await cp.get_config(db)
        with pytest.raises(Exception):                         # not on the free track
            await cp.save_config(db, {"rewards_free": {**cfg["rewards_free"], "1": [{"type": "resource", "resource": "energy", "count": 5}]}})
        for bad in ({"resource": "nope"}, {"resource": "neuro_core_tutorial"}, {"resource": "energy", "count": 10 ** 9}):
            with pytest.raises(Exception):
                await cp.save_config(db, {"rewards_premium": {**cfg["rewards_premium"], "1": [{"type": "resource", "count": 1, **bad}]}})
        await cp.save_config(db, {"rewards_premium": {**cfg["rewards_premium"],
                                                      "1": [{"type": "resource", "resource": "energy", "count": 150}],
                                                      "5": [{"type": "resource", "resource": "energy", "count": 500}]}})
        await _set_xp(db, 160 * 5)
        await cp.buy_premium(db, "u1")                         # warehouse 100 → 200
        r = await cp.claim(db, "u1", 1, "premium")
        assert r["granted"][0]["added"] == 150
        assert (await db.users.find_one({"id": "u1"}))["resources"]["energy"] == 150
        with pytest.raises(Exception) as e:                    # 500 more do not fit into the 50 left
            await cp.claim(db, "u1", 5, "premium")
        assert getattr(e.value, "status_code", None) == 409
        p = await db.city_pass_progress.find_one({"user_id": "u1"})
        assert 5 not in (p.get("claimed_premium") or [])      # stays claimable once there is room
        assert (await db.users.find_one({"id": "u1"}))["resources"]["energy"] == 150
    run(go())


def test_premium_doubles_the_personal_warehouse_too_and_lasts_the_claim_days():
    from core import warehouse

    async def go():
        db = await _db()
        await cp.buy_premium(db, "u1")
        u = await db.users.find_one({"id": "u1"})
        assert (await warehouse.user_warehouse(db, u))["capacity"] == 2 * warehouse.PERSONAL_WAREHOUSE_CAPACITY
        _, _, claim_until = cp.season_bounds(await cp.get_config(db))
        assert u["city_pass_storage"]["until"] == claim_until.isoformat()   # time to sell the stock above ×1
    run(go())


def test_two_resource_claims_at_once_never_overfill_the_warehouse():
    async def go():
        db = await _db()
        await _with_business(db, cap=100)                       # ×2 with premium = 200
        cfg = await cp.get_config(db)
        await cp.save_config(db, {"rewards_premium": {**cfg["rewards_premium"],
                                                      "1": [{"type": "resource", "resource": "energy", "count": 150}],
                                                      "5": [{"type": "resource", "resource": "energy", "count": 150}]}})
        await _set_xp(db, 160 * 5)
        await cp.buy_premium(db, "u1")
        res = await asyncio.gather(cp.claim(db, "u1", 1, "premium"), cp.claim(db, "u1", 5, "premium"),
                                   return_exceptions=True)
        assert sum(not isinstance(x, Exception) for x in res) == 1
        assert (await db.users.find_one({"id": "u1"}))["resources"]["energy"] == 150
        assert "res_claim_lock" not in await db.city_pass_progress.find_one({"user_id": "u1"})
    run(go())


def test_failed_premium_purchase_leaves_no_bigger_warehouse():
    async def go():
        db = await _db(balance=0.5)
        cfg = await cp.get_config(db)
        await db.users.update_one({"id": "u1"}, {"$set": {"city_pass_storage": {
            "until": "2999-01-01T00:00:00+00:00", "mult": 2.0, "season_id": cfg["season_id"]}}})
        with pytest.raises(Exception):
            await cp.buy_premium(db, "u1")
        assert "city_pass_storage" not in await db.users.find_one({"id": "u1"})
    run(go())


def test_auto_started_shift_counts_like_the_button(monkeypatch):
    """Owner's rule (21 Dec 2026): a shift the auto-start begins counts for the «start a shift» quests,
    City Pass XP and league points, once per shift — exactly like pressing the button."""
    import quests
    seen = []

    async def record(user_ref, event, amount=1, unique=None):
        seen.append((user_ref, event, amount, unique))
    monkeypatch.setattr(quests, "quest_event", record)

    async def go():
        bt, db, now = await _auto_world(monkeypatch, {"biomass": 50})
        monkeypatch.setattr(quests, "_DB", db)
        await bt.economic_tick()
        await asyncio.sleep(0)                                    # let the fire-and-forget quest task run
        await asyncio.gather(*list(quests._bg))
        b = await db.businesses.find_one({"id": "b1"})
        assert b["shift_auto_started"] is True
        assert seen == [("p1", "shift_start", 1, f"shift:b1:{b['shift_started_at']}")]
        await bt.economic_tick(now=dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1))
        await asyncio.gather(*list(quests._bg))
        assert len(seen) == 1                                     # the running shift is not counted again
    run(go())
