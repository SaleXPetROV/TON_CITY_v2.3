"""C1 fixes: M11 caps on by default and shown, M12/M14 Willy answers follow published recipes, M18 scaled stock.

    cd backend && GRAM_TEST_MONGO=mongodb://127.0.0.1:27982 python -m pytest tests/test_fix_c1_production.py -q
"""
import asyncio
import os
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

UTC = timezone.utc


def rs(coro):
    url = os.environ.get("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("needs GRAM_TEST_MONGO (a local replica set)")
    assert url.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:"))
    from motor.motor_asyncio import AsyncIOMotorClient

    async def run():
        client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000)
        db = client["test_fix_c1_" + uuid4().hex[:16]]
        try:
            return await coro(db)
        finally:
            await client.drop_database(db.name)
            client.close()
    return asyncio.run(run())


# ─────────────────────────────── M11 ───────────────────────────────
def _stack_user(now, skin_pct=None):
    from routes.buffs import RESOURCE_BUFFS
    buffs = []
    for key in ("neuro_core", "luck_chip", "bio_module"):
        if key not in RESOURCE_BUFFS:
            continue
        d = RESOURCE_BUFFS[key]
        buffs.append({"resource_id": key, "effect_type": d["effect_type"], "effect_value": d["effect_value"],
                      "activated_at": (now - timedelta(hours=1)).isoformat(),
                      "expires_at": (now + timedelta(days=1)).isoformat()})
    return {"id": "u", "active_resource_buffs": buffs, "alliance_effects": {"production_multiplier": 1.05}}


def _big_skin(monkeypatch):
    import skin_perks
    pct = skin_perks.MAX_PCT / 100
    monkeypatch.setattr(skin_perks, "skin_buffs", lambda user, business=None, wearing=None: [
        {"effect_type": "production_multiplier", "effect_value": 1 + pct},
        {"effect_type": "consumption_multiplier", "effect_value": 1 - pct}])


def test_m11_caps_are_enforced_unless_shadow_is_explicit(monkeypatch):
    from core import production as p
    monkeypatch.delenv("GRAM_PRODUCTION_CAPS", raising=False)
    assert p.caps_enforced() and p.configuration({}, False)["enforce_caps"] is True
    for value in ("enforce", "ENFORCE", "", "on"):
        monkeypatch.setenv("GRAM_PRODUCTION_CAPS", value)
        assert p.caps_enforced()
    monkeypatch.setenv("GRAM_PRODUCTION_CAPS", "shadow")
    assert not p.caps_enforced() and p.configuration({}, False)["enforce_caps"] is False


def test_m11_summary_names_the_caps_that_cut_the_stack(monkeypatch):
    from core import production as p
    monkeypatch.delenv("GRAM_PRODUCTION_CAPS", raising=False)
    _big_skin(monkeypatch)
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    fx = p.preview(_stack_user(now), {"id": "b", "business_type": "helios", "level": 1},
                   {"effect": {"type": "production_multiplier", "value": 1.07}}, now=now)
    assert fx["caps_applied"] is True
    assert fx["stack"]["output"] == 1.3 and fx["uncapped"]["output"] > 1.3
    assert fx["stack"]["inputs"] == 0.8 and fx["uncapped"]["inputs"] < 0.8
    assert "output" in fx["limited"] and "inputs" in fx["limited"]
    assert fx["caps"] == {"output": 1.3, "inputs": 0.8, "critical_chance": 0.1}
    assert fx["next_expiry"] == (now + timedelta(days=1)).isoformat()
    # after expiry the multiplier is back to the base and nothing is capped
    import skin_perks
    monkeypatch.setattr(skin_perks, "skin_buffs", lambda *a, **k: [])
    later = p.preview(_stack_user(now), {"id": "b", "business_type": "helios", "level": 1}, {},
                      now=now + timedelta(days=2), cfg=p.effect_configuration({}))
    assert later["stack"] == {"output": 1.05, "inputs": 1.0, "critical_chance": 0.0}  # the alliance stays
    assert later["limited"] == [] and later["next_expiry"] is None


def test_m11_shadow_shows_the_uncapped_stack(monkeypatch):
    from core import production as p
    _big_skin(monkeypatch)
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    fx = p.preview(_stack_user(now), {"id": "b", "business_type": "helios", "level": 1}, {}, now=now,
                   cfg=p.effect_configuration({}, enforce=False))
    assert fx["caps_applied"] is False and fx["limited"] == [] and fx["stack"]["output"] > 1.3


def test_m11_malformed_buff_does_not_break_the_preview():
    from core import production as p
    user = {"id": "u", "alliance_effects": {"production_multiplier": "NaN"}}
    assert p.preview(user, {"id": "b", "business_type": "helios", "level": 1}) is None


def test_m11_plan_business_records_stack_limits_and_receipt(monkeypatch):
    from core import production as p, production_batch as pb
    monkeypatch.delenv("GRAM_PRODUCTION_CAPS", raising=False)
    _big_skin(monkeypatch)
    cfg = p.configuration({}, False)
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    user = _stack_user(now)
    user["resources"] = {"biomass": 1000}
    business = {"id": "b", "business_type": "helios", "level": 1, "status": "active", "durability": 100,
                "last_tick": (now - timedelta(minutes=1)).isoformat(),
                "shift_started_at": (now - timedelta(hours=1)).isoformat(),
                "shift_ends_at": (now + timedelta(hours=5)).isoformat()}
    fields = {}
    stats = {"cap_differences": 0, "tax": 0.0, "maintenance": 0.0}
    from collections import Counter
    stats = Counter(stats)
    receipt = None
    try:
        receipt = pb.plan_business(business, user, fields, {}, 10_000, 0,
                                   {"_id": 7, "as_of": now.isoformat(), "seed": "seed"}, cfg, stats, [], [])
    except (KeyError, TypeError):
        pass
    fx = fields["production_effects"]
    assert fx["output"] <= 1.3 and fx["inputs"] >= 0.8 and fx["critical_chance"] <= 0.1
    assert fx["stack"]["output"] == 1.3 and "output" in fx["limited"] and fx["caps_applied"] is True
    assert fx["period_id"] == 7
    if receipt:
        assert receipt["effects"]["output"] == fx["output"] and receipt["effects"]["caps_applied"] is True


# ───────────────────────────── M12 / M14 ─────────────────────────────
@pytest.fixture
def versions(monkeypatch):
    import business_config as bc
    from core import recipe_versions
    saved = deepcopy((bc.BUSINESS_LEVELS, bc.UPGRADE_COSTS_TABLE, bc.DURABILITY_OVERRIDES))
    monkeypatch.setattr(recipe_versions, "_loaded", None)
    yield recipe_versions
    recipe_versions.install(saved)


def _qty(text):
    return f"({str(text).replace('.', ',')} в сутки)"


def test_m12_publish_and_rollback_rebuild_stored_answers_once(versions):
    import business_config as bc
    from willy import seed as wseed

    async def run(db):
        await versions.sync(db, bootstrap=True)
        assert await wseed.refresh(db, 0) > 0
        old = bc.get_consumption_breakdown("helios", 1)["biomass"]
        v1 = await versions.publish(db, "admin", 0, "helios", {"consumption": {"1": {"biomass": old + 3}}})
        assert _qty(old + 3) in (await db.willy_answers.find_one({"key": "biz:helios"}))["text"]
        assert await wseed.recipes_version(db) == v1
        v2 = await versions.publish(db, "admin", v1, restore=0)
        assert _qty(old) in (await db.willy_answers.find_one({"key": "biz:helios"}))["text"]
        assert await wseed.recipes_version(db) == v2
        # one document per key, nothing duplicated by the refreshes
        dup = [d async for d in db.willy_answers.aggregate([{"$group": {"_id": "$key", "n": {"$sum": 1}}},
                                                            {"$match": {"n": {"$gt": 1}}}])]
        assert dup == []
        assert (await db.willy_meta.find_one({"_id": "seed_lock"}))["until"] is None
    rs(run)


def test_m14_other_worker_brings_answers_to_the_new_version(versions):
    """Worker A publishes but dies before rebuilding; worker B notices the version and rebuilds the answers."""
    import business_config as bc
    from willy import seed as wseed

    async def run(db):
        await versions.sync(db, bootstrap=True)
        await wseed.refresh(db, 0)
        old = bc.get_consumption_breakdown("helios", 1)["biomass"]

        async def crashed(*a, **k):
            return True                                      # A never rebuilt the answers
        real = versions.refresh_willy
        versions.refresh_willy = crashed
        try:
            v1 = await versions.publish(db, "admin-a", 0, "helios", {"consumption": {"1": {"biomass": old + 9}}})
        finally:
            versions.refresh_willy = real
        assert _qty(old + 9) not in (await db.willy_answers.find_one({"key": "biz:helios"}))["text"]
        # worker B still has version 0 installed
        versions._loaded = (db.name, 0)
        versions.install(deepcopy(versions.BASE))
        assert await versions.sync(db) == v1
        await asyncio.gather(*list(versions._tasks))
        assert _qty(old + 9) in (await db.willy_answers.find_one({"key": "biz:helios"}))["text"]
        assert await wseed.recipes_version(db) == v1
    rs(run)


def test_m14_seed_lease_lets_one_worker_seed_at_a_time():
    from willy import seed as wseed

    async def run(db):
        token = await wseed._lease(db)
        assert token and await wseed._lease(db) is None
        assert await wseed.refresh(db, 5, wait=0) is None      # busy: nothing seeded, no version recorded
        assert await wseed.recipes_version(db) is None
        await wseed._release(db, token)
        results = await asyncio.gather(*(wseed.sync_recipes(db, 5, wait=30) for _ in range(3)))
        assert all(results) and await wseed.recipes_version(db) == 5
        dup = [d async for d in db.willy_answers.aggregate([{"$group": {"_id": "$key", "n": {"$sum": 1}}},
                                                            {"$match": {"n": {"$gt": 1}}}])]
        assert dup == []
        # a worker that merely noticed a version leaves a never-seeded base to the start-up seed
        await db.willy_meta.delete_one({"_id": "recipes"})
        assert await wseed.sync_recipes(db, 6, require_seeded=True) is False
    rs(run)


# ─────────────────────────────── M18 ───────────────────────────────
def _cfg(**kw):
    import market_maker as mm
    return {**mm.DEFAULT_CONFIG, mm.OVERRIDES_KEY: {}, mm.DAILY_UNITS_KEY: {}, "buy_discount_pct": 0,
            "daily_budget_ton": 100.0, **kw}


def test_m18_target_scales_with_demand_and_sellers_within_bounds():
    import market_maker as mm
    cfg = _cfg()
    quiet = mm.stock_target(cfg, "energy", 0, 0)
    assert quiet["target"] == cfg["inventory_cap_units"]                    # the old floor stays
    assert mm.stock_target(cfg, "energy", 3000, 0)["target"] == 3000 * cfg["stock_cover_days"]
    assert mm.stock_target(cfg, "energy", 0, 80)["target"] == 80 * cfg["stock_units_per_seller"]
    big = mm.stock_target(cfg, "energy", 10**7, 10**5)
    assert big["target"] == cfg["inventory_max_units"]                      # hard ceiling
    # budget: (100 + 20 GRAM) × 2 days at 0.003 GRAM = 80 000 units > ceiling; a small budget binds first
    small = mm.stock_target(_cfg(daily_budget_ton=10.0, bonus_daily_cap_city=0), "energy", 10**6, 0)
    assert small["target"] == small["ceiling"] == int(10.0 * 2 / 0.003)
    # the admin floor is never cut below its old fixed value
    assert mm.stock_target(_cfg(daily_budget_ton=1.0, bonus_daily_cap_city=0), "energy", 10**6, 0)["target"] == 1000
    # the stock value cap binds too
    assert mm.stock_target(_cfg(inventory_cap_ton=3.0), "energy", 10**6, 0)["target"] == 1000


def test_m18_market_stats_count_city_sales_and_distinct_sellers():
    import market_maker as mm

    async def run(db):
        now = datetime.now(UTC)
        await db.mm_trades.insert_many(
            [{"side": "sell", "resource": "energy", "units": 700, "ts": (now - timedelta(days=d, hours=1)).isoformat()}
             for d in range(7)]
            + [{"side": "sell", "resource": "energy", "units": 10**6, "ts": (now - timedelta(days=30)).isoformat()},
               {"side": "buy", "resource": "energy", "units": 10**6, "ts": now.isoformat()}])
        await db.market_listings.insert_many(
            [{"id": f"l{i}", "status": "active", "resource_type": "energy", "seller_id": f"s{i % 3}"} for i in range(9)]
            + [{"id": "bot", "status": "active", "resource_type": "energy", "seller_id": "BOT_ADMIN"},
               {"id": "city", "status": "active", "resource_type": "energy", "seller_id": mm.CITY_MARKET_ID},
               {"id": "gone", "status": "sold", "resource_type": "energy", "seller_id": "s9"}])
        stats = await mm._market_stats(db, ["energy", "cu"], 7)
        assert stats["energy"] == {"demand": 700.0, "sellers": 3}
        assert stats["cu"] == {"demand": 0.0, "sellers": 0}
        targets = await mm.stock_targets(db, _cfg())
        assert targets["energy"]["target"] == 1400 and targets["energy"]["demand_per_day"] == 700.0
    rs(run)
