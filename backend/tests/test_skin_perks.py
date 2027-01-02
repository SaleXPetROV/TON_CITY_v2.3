"""Skin buffs (backend/skin_perks.py): a skin group's buff works like a tier-3 buff for its owners, old and new, on the
ONE business the skin stands on (sale tax / withdrawal: the whole account while it stands on one) — and is not a booster.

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
                                   "skin_on": {"winter": "b-old"}, "created_at": "2024-03-01T10:00:00"})
        on_old, on_new = {"id": "b-old", "skin_group": "winter"}, {"id": "b-new", "skin_group": "winter"}
        await db.users.insert_one({"id": "new", "created_at": NOW.isoformat()})
        r = await sp.set_perk(db, "winter", "production_multiplier", 12)
        assert r["owners_updated"] == 1
        old = await db.users.find_one({"id": "old"})
        assert [b["effect_value"] for b in resource_buffs(old, on_old)] == [1.12]
        assert await sp.grant(db, "new", "winter") is True                       # given now: buff comes with it,
        new = await db.users.find_one({"id": "new"})
        assert resource_buffs(new, on_new) == []                                 # … once he puts it on a business
        await db.users.update_one({"id": "new"}, {"$set": {"skin_on.winter": "b-new"}})
        assert resource_buffs(await db.users.find_one({"id": "new"}), on_new)[0]["effect_type"] == "production_multiplier"
        await sp.set_perk(db, "winter", "repair_cost_multiplier", 30)            # the admin changes it: everybody
        assert [resource_buffs(await db.users.find_one({"id": u}), b)[0]["effect_value"]
                for u, b in (("old", on_old), ("new", on_new))] == [0.7, 0.7]
        await db.users.update_one({"id": "old"}, {"$pull": {"available_skins": "winter"}})
        assert resource_buffs(await db.users.find_one({"id": "old"}), on_old) == []   # not owned → no buff at once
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
    u = {"available_skins": ["winter"], "active_resource_buffs": [t3], "skin_on": {"winter": "b1"},
         "skin_perks": {"winter": sp._entry("winter", {"effect_type": "production_multiplier", "pct": 10})}}
    b1, b2 = {"id": "b1", "skin_group": "winter"}, {"id": "b2"}
    assert active_effects(u) == ["t3:neuro_core"]                                  # one booster slot taken, not two
    assert abs(get_user_production_buff(u, b1) - 1.08 * 1.10) < 1e-9
    assert abs(get_user_production_buff({**u, "active_resource_buffs": []}, b1) - 1.10) < 1e-9
    assert abs(get_user_production_buff(u, b2) - 1.08) < 1e-9                       # another business: tier-3 only


def test_skin_discounts_stack_with_tier3_in_the_sale_tax_and_withdrawal_math():
    from server_parts import server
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


def test_a_business_buff_works_only_where_the_skin_stands_and_an_account_buff_while_it_stands_anywhere():
    u = {"available_skins": ["winter", "neon"], "skin_on": {"winter": "b1", "neon": "b2"},
         "skin_perks": {"winter": sp._entry("winter", {"effect_type": "wear_reduction", "pct": 20}),
                        "neon": sp._entry("neon", {"effect_type": "withdrawal_fee_multiplier", "pct": 10})}}
    b1, b2, b3 = {"id": "b1", "skin_group": "winter"}, {"id": "b2", "skin_group": "neon"}, {"id": "b3"}
    kinds = lambda **k: sorted(b["effect_type"] for b in sp.skin_buffs(u, **k))           # noqa: E731
    assert sp.account_skin_business_ids(u) == ["b2"]                                       # the caller checks these
    assert kinds(business=b1) == ["wear_reduction"]                                       # account buff: unchecked → no
    assert kinds(business=b3) == [] and kinds() == []
    assert kinds(business={"id": "b1", "skin_group": "standard"}) == []                   # reskinned
    assert kinds(wearing={("b1", "winter")}) == []                                        # neon left its business
    assert kinds(business=b3, wearing={("b2", "neon")}) == ["withdrawal_fee_multiplier"]  # account buff: everywhere
    assert kinds(business=b1, wearing={("b2", "neon")}) == ["wear_reduction", "withdrawal_fee_multiplier"]
    assert sp.skin_mult(u, b1, "wear_reduction") == 0.8 and sp.skin_mult(u, b3, "wear_reduction") == 1.0
    assert sp.holds_skin(u, b1) and not sp.holds_skin(u, b3)
    assert sp.skin_buffs({**u, "skin_on": {}}, business=b1) == []                          # on no business: nothing


def test_a_buffed_skin_stands_on_one_business_at_a_time():
    async def go():
        import httpx
        from fastapi import FastAPI
        from routes.skins import create_skins_user_router
        db = await _db()
        await db.business_skins.insert_one({"group_key": "winter", "group_name": "Зимний", "business_type": "bio_farm", "level": 0, "image": "z"})
        await db[sp.COLLECTION].insert_one({"group_key": "winter", "effect_type": "production_multiplier", "pct": 10})
        await db.users.insert_one({"id": "p", "available_skins": ["winter", "neon"]})
        for bid, t in (("b1", "helios"), ("b2", "bio_farm"), ("b3", "helios")):
            await db.businesses.insert_one({"id": bid, "owner": "p", "business_type": t, "level": 1})

        class U:
            id = "p"
        app = FastAPI()
        app.include_router(create_skins_user_router(db, lambda: U()))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            put = lambda b, g: c.post("/api/skins/apply", json={"business_id": b, "group_key": g})   # noqa: E731
            r = (await put("b1", "winter")).json()
            assert r["moved_from"] == 0 and r["perk"]["pct"] == 10
            assert (await db.users.find_one({"id": "p"}))["skin_on"] == {"winter": "b1"}
            r = (await put("b2", "winter")).json()                                   # moved: it leaves b1
            assert r["moved_from"] == 1 and r["moved_ids"] == ["b1"]
            assert "skin_group" not in await db.businesses.find_one({"id": "b1"})
            assert (await db.users.find_one({"id": "p"}))["skin_on"] == {"winter": "b2"}
            await put("b1", "neon"); await put("b3", "neon")                       # no buff: on as many as he likes
            assert await db.businesses.count_documents({"skin_group": "neon"}) == 2
            await put("b2", "standard")                                              # taken off: no buff anywhere
            assert (await db.users.find_one({"id": "p"})).get("skin_on") == {}
    run(go())


def test_players_who_wore_a_buffed_skin_before_the_rule_keep_the_buff_on_one_business():
    async def go():
        db = await _db()
        # before the deploy: «winter» on three businesses of «old», no skin_on; «idle» owns it but wears it nowhere
        await db.users.insert_many([{"id": "old", "wallet_address": "EQold", "available_skins": ["winter"]},
                                    {"id": "idle", "available_skins": ["winter"]}])
        await db.businesses.insert_many([{"id": "a", "owner": "old", "level": 2, "skin_group": "winter"},
                                         {"id": "b", "owner": "EQold", "level": 7, "skin_group": "winter"},
                                         {"id": "c", "owner": "old", "level": 9, "skin_group": "winter", "rental_id": "r1"}])
        await sp.set_perk(db, "winter", "production_multiplier", 10)         # the admin gives the group a buff
        old = await db.users.find_one({"id": "old"})
        assert old["skin_on"] == {"winter": "c"}                               # the rented one (its skin cannot change)
        assert [b.get("skin_group") async for b in db.businesses.find({}, {"_id": 0}).sort("id", 1)] == [None, None, "winter"]
        assert (await db.users.find_one({"id": "idle"}))["skin_on"] == {"winter": ""}
        assert resource_buffs(old, {"id": "c", "skin_group": "winter"})[0]["effect_value"] == 1.1
        await sp.sync_all(db)                                                  # the next start: nothing moves
        assert (await db.users.find_one({"id": "old"}))["skin_on"] == {"winter": "c"}
        await sp.clear_perk(db, "winter")                                      # no buff: the skin is free again
        assert "winter" not in ((await db.users.find_one({"id": "old"})).get("skin_on") or {})
    run(go())


def test_a_buffed_skin_on_a_rented_business_does_not_move():
    async def go():
        import httpx
        from fastapi import FastAPI
        from routes.skins import create_skins_user_router
        db = await _db()
        await db[sp.COLLECTION].insert_one({"group_key": "winter", "effect_type": "production_multiplier", "pct": 10})
        await db.users.insert_one({"id": "p", "available_skins": ["winter"], "skin_on": {"winter": "b1"}})
        await db.businesses.insert_many([{"id": "b1", "owner": "p", "business_type": "helios", "skin_group": "winter", "rental_id": "r"},
                                         {"id": "b2", "owner": "p", "business_type": "helios"}])

        class U:
            id = "p"
        app = FastAPI()
        app.include_router(create_skins_user_router(db, lambda: U()))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/skins/apply", json={"business_id": "b2", "group_key": "winter"})
            assert r.status_code == 409
        assert (await db.businesses.find_one({"id": "b1"}))["skin_group"] == "winter"
        assert "skin_group" not in await db.businesses.find_one({"id": "b2"})
    run(go())
