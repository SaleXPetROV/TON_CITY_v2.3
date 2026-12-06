"""Skin buffs (backend/skin_perks.py): a skin group's buff works for its owners like a tier-3 buff — on every place
that applies tier-3 effects, for old and new players — and is not a booster.

    cd backend && python -m pytest tests/test_skin_perks.py -q
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
import skin_perks as sp  # noqa: E402
from core.effects import active_effects, resource_buffs  # noqa: E402

NOW = datetime.now(timezone.utc)


def run(c):
    return asyncio.run(c)


async def _db():
    db = mongomock_motor.AsyncMongoMockClient()["skins"]
    await db.business_skins.insert_many([{"group_key": "winter", "group_name": "Зимний", "business_type": "helios", "level": 0, "image": "x"},
                                         {"group_key": "neon", "group_name": "Неон", "business_type": "helios", "level": 0, "image": "y"}])
    return db


def test_percent_becomes_the_effect_value():
    assert sp.perk_value("production_multiplier", 10) == 1.1
    assert sp.perk_value("repair_cost_multiplier", 20) == 0.8
    assert sp.perk_value("withdrawal_fee_multiplier", 25) == 0.75
    assert sp.perk_value("crit_chance_bonus", 5) == 0.05
    with pytest.raises(ValueError):
        sp.clean_perk("production_multiplier", 80)
    with pytest.raises(ValueError):
        sp.clean_perk("free_money", 5)


def test_old_owners_get_the_buff_and_lose_it_with_the_skin():
    async def go():
        db = await _db()
        # a player from 2024: wallet-era doc, the skin given long ago by a partner quest, no skin_perks field
        await db.users.insert_one({"id": "old", "wallet_address": "EQold", "available_skins": ["winter"],
                                   "created_at": "2024-03-01T10:00:00"})
        await db.users.insert_one({"id": "new", "created_at": NOW.isoformat()})
        r = await sp.set_perk(db, "winter", "production_multiplier", 12)
        assert r["owners_updated"] == 1
        old = await db.users.find_one({"id": "old"})
        assert [b["effect_value"] for b in resource_buffs(old)] == [1.12]
        assert await sp.grant(db, "new", "winter") is True                       # given now: buff comes with it
        assert resource_buffs(await db.users.find_one({"id": "new"}))[0]["effect_type"] == "production_multiplier"
        await sp.set_perk(db, "winter", "repair_cost_multiplier", 30)            # the admin changes it: everybody
        assert {resource_buffs(u)[0]["effect_value"] async for u in db.users.find({})} == {0.7}
        await db.users.update_one({"id": "old"}, {"$pull": {"available_skins": "winter"}})
        assert resource_buffs(await db.users.find_one({"id": "old"})) == []      # not owned → no buff at once
        await sp.clear_perk(db, "winter")
        assert "winter" not in ((await db.users.find_one({"id": "new"})).get("skin_perks") or {})
    run(go())


def test_sync_all_fixes_skins_given_by_old_code():
    async def go():
        db = await _db()
        await db.business_skins.insert_one({"group_key": "x", "group_name": "X", "business_type": "helios", "level": 0})
        await db[sp.COLLECTION].insert_one({"group_key": "neon", "effect_type": "trade_fee_multiplier", "pct": 15})
        await db.users.insert_one({"id": "u", "available_skins": ["neon"]})
        await db.users.insert_one({"id": "v", "available_skins": [], "skin_perks": {"gone": {"effect_type": "x"}}})
        await sp.sync_all(db)
        assert (await db.users.find_one({"id": "u"}))["skin_perks"]["neon"]["effect_value"] == 0.85
        assert (await db.users.find_one({"id": "v"}))["skin_perks"] == {}
    run(go())


def test_a_skin_buff_is_not_a_booster_and_stacks_with_tier3():
    from game_systems import get_user_production_buff
    t3 = {"resource_id": "neuro_core", "effect_type": "production_multiplier", "effect_value": 1.08,
          "expires_at": (NOW + timedelta(days=3)).isoformat()}
    u = {"available_skins": ["winter"], "active_resource_buffs": [t3],
         "skin_perks": {"winter": sp._entry("winter", {"effect_type": "production_multiplier", "pct": 10})}}
    assert active_effects(u) == ["t3:neuro_core"]                                  # one booster slot taken, not two
    assert abs(get_user_production_buff(u) - 1.08 * 1.10) < 1e-9
    assert abs(get_user_production_buff({**u, "active_resource_buffs": []}) - 1.10) < 1e-9


def test_skin_discounts_stack_with_tier3_in_the_sale_tax_and_withdrawal_math():
    import server
    buffs = [{"id": "license_token", "effect": {"type": "trade_fee_multiplier", "value": 0.85}, "source": "resource"},
             {"id": "skin:winter", "effect": {"type": "trade_fee_multiplier", "value": 0.9}, "source": "skin"}]
    assert abs(server._buff_value_for(buffs, "trade_fee_multiplier", 1.0) - 0.85 * 0.9) < 1e-9
    assert abs(server._buff_value_for(buffs[1:], "trade_fee_multiplier", 1.0) - 0.9) < 1e-9
    crit = [{"id": "luck_chip", "effect": {"type": "crit_chance_bonus", "value": 0.05}, "source": "resource"},
            {"id": "skin:winter", "effect": {"type": "crit_chance_bonus", "value": 0.05}, "source": "skin"}]
    assert abs(server._buff_value_for(crit, "crit_chance_bonus", 0.0) - 0.10) < 1e-9          # a skin chance adds
    assert abs(server._buff_value_for(crit[1:], "crit_chance_bonus", 0.0) - 0.05) < 1e-9
    wear = [{"id": "war_protocol", "effect": {"type": "wear_reduction", "value": 0.75}, "source": "resource"},
            {"id": "skin:winter", "effect": {"type": "wear_reduction", "value": 0.9}, "source": "skin"}]
    assert abs(server._buff_value_for(wear, "wear_reduction", 1.0) - 0.675) < 1e-9
