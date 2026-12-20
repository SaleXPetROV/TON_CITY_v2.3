"""Resource arithmetic, including a restart and adversarial modifier stacks."""
import itertools
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import random

import pytest
from bson import BSON

import business_config as bc
from core import production as p

NOW = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def cfg():
    return p.configuration({}, False)


@pytest.mark.parametrize("level", [1, 2, 3])
def test_1440_ticks_and_bson_restart(cfg, level):
    b = {"level": level, "business_type": "validator"}
    recipe = p.recipe_for(b, cfg)
    stock = dict(recipe["inputs"])
    for minute in range(1440):
        c = p.plan_cycle(b, stock, recipe, p.MINUTE_US, p.ONE, p.ONE, 10_000)
        assert c.produced > 0
        p.apply_cycle(stock, recipe["produces"], c)
        b.update(production_carry=c.carry, consumption_carry=c.input_carry)
        if minute == 714:
            b, stock = [BSON(BSON.encode(doc)).decode() for doc in (b, stock)]
            assert b["production_carry"]["neuro_core"]
    assert stock == {"energy": 0, "neurocode": 0, "neuro_core": bc.get_production("validator", level)}
    assert b["production_carry"]["neuro_core"] == 0
    assert b["consumption_carry"] == {"energy": 0, "neurocode": 0}


@pytest.mark.parametrize("limit,elapsed,mult", [(1000, 1, 1), (1000, p.MINUTE_US, 0), (1, p.MINUTE_US, 1)])
def test_no_consumption_without_output(cfg, limit, elapsed, mult):
    b = {"business_type": "validator"}
    recipe = p.recipe_for(b, cfg)
    stock = dict(recipe["inputs"])
    c = p.plan_cycle(b, stock, recipe, elapsed, Decimal(mult), p.ONE, limit)
    assert c.produced == 0 and not c.consumed and not c.carry and not c.input_carry
    p.apply_cycle(stock, "neuro_core", c)
    assert stock == recipe["inputs"]


def test_partial_run_uses_remaining_two_of_seven():
    stock = {"energy": 10}
    for need, expected in ((8, 8), (7, 2)):
        recipe = {"inputs": {"energy": need}, "produces": "chips", "output": need}
        c = p.plan_cycle({}, stock, recipe, p.DAY_US, p.ONE, p.ONE, 1000)
        p.apply_cycle(stock, "chips", c)
        assert c.consumed == {"energy": expected * p.MICRO}
        assert c.produced == expected * p.MICRO and c.partial == (need != expected)
    assert stock == {"energy": 0, "chips": 10}


def test_carry_and_stock_invariants_for_recipes_and_shortages(cfg):
    rng = random.Random(20261216)
    for recipe in cfg["recipes"].values():
        for _ in range(10):
            stock = {k: round(v * rng.random() / 4, 6) for k, v in recipe["inputs"].items()}
            before = dict(stock)
            elapsed = rng.randint(1, p.MAX_CATCHUP_US)
            output = Decimal(rng.choice(["0", "0.8", "1.0", "1.3"]))
            cost = Decimal(rng.choice(["0.8", "1"]))
            c = p.plan_cycle({}, stock, recipe, elapsed, output, cost, 100_000)
            assert all(p.available(stock, k) >= v for k, v in c.consumed.items())
            if not c.produced:
                assert not c.consumed and not c.carry
            else:
                assert c.produced <= int(recipe["output"] * output * p.MICRO * elapsed / p.DAY_US)
                assert all(0 <= v < p.DAY_US for v in [*c.carry.values(), *c.input_carry.values()])
            p.apply_cycle(stock, recipe["produces"], c)
            for key, old in before.items():
                assert p.available(stock, key) == int(Decimal(str(old))*p.MICRO) - c.consumed.get(key, 0)


def test_effective_wear_scoped_and_expiring(cfg):
    b = {"business_type": "helios", "id": "b", "skin_group": "winter", "last_wear_update": NOW - timedelta(hours=1)}
    entry = {"resource_id": "war_protocol", "effect_type": "wear_reduction", "effect_value": 0.75,
             "expires_at": (NOW + timedelta(hours=1)).isoformat()}
    user = {"active_resource_buffs": [entry, entry], "skin_on": {"winter": "b"}, "available_skins": ["winter"],
            "skin_perks": {"winter": {"effect_type": "wear_reduction", "effect_value": 0.5}}}
    effects = p.effective_buffs(user, b, {}, cfg, NOW)
    assert effects.wear == Decimal("0.375")
    assert p.calculate_effective_wear(b, effects, cfg, NOW) == pytest.approx(100 - 1.25 * .375)
    assert p.calculate_effective_wear(b, effects, cfg, NOW, shortage=True) == pytest.approx(100 - 1.25 * .375 * 1.5)
    b["id"] = "untouched"
    assert p.effective_buffs(user, b, {}, cfg, NOW).wear == Decimal(".75")
    assert p.effective_buffs(user, b, {}, cfg, NOW + timedelta(hours=1)).wear == 1


def test_multiplier_candidates_cover_all_stacks(cfg):
    entries = [dict(resource_id=k, expires_at=(NOW + timedelta(hours=2)).isoformat(), **v)
               for k, v in cfg["boosts"].items()]
    skin = [("production_multiplier", 1.50), ("consumption_multiplier", .50), ("crit_chance_bonus", .50)]
    for stack, (kind, value), patron, district in itertools.product(
            itertools.combinations(entries, 2), skin, cfg["patron_buffs"].values(), (0.90, 1.05)):
        b = {"id": "b", "skin_group": "test", "district_id": 1}
        user = {"active_resource_buffs": stack, "available_skins": ["test"], "skin_on": {"test": "b"},
                "skin_perks": {"test": {"effect_type": kind, "effect_value": value}},
                "alliance_effects": {"production_multiplier": 1.05}}
        fx = p.effective_buffs(user, b, {"effect": patron}, {**cfg, "districts": {"1": district}}, NOW)
        for seed in ("a", "b", "c"):
            out, cost, critical = p.modifiers(fx, seed, "b", capped=True)
            assert out <= p.MAX_OUTPUT and cost >= p.MIN_INPUT and critical <= p.MAX_CRIT
    # Even successful free-cycle and critical rolls respect the final caps.
    assert p.modifiers(p.Effects(crit=p.ONE, free=p.ONE), "a", "b", capped=True)[1] == p.MIN_INPUT


def test_catchup_capped_by_shift_and_activation(cfg):
    assert p.micros_elapsed({"last_tick": NOW - timedelta(days=14)}, NOW) == p.MAX_CATCHUP_US
    assert p.micros_elapsed({"last_tick": NOW - timedelta(days=14), "shift_started_at": NOW}, NOW) == 0
    assert p.micros_elapsed({}, NOW) == p.MINUTE_US


def test_complete_day_matches_every_t3_recipe_at_low_levels(cfg):
    recipes = [(key, r) for key, r in cfg["recipes"].items()
               if r["tier"] == 3 and int(key.rsplit(":", 1)[1]) in (1, 2, 3)]
    assert len(recipes) == 21
    for key, recipe in recipes:
        stock = dict(recipe["inputs"])
        b = {}
        for _ in range(1440):
            cycle = p.plan_cycle(b, stock, recipe, p.MINUTE_US, p.ONE, p.ONE, 100_000)
            p.apply_cycle(stock, recipe["produces"], cycle)
            b.update(production_carry=cycle.carry, consumption_carry=cycle.input_carry)
        assert stock[recipe["produces"]] == recipe["output"], key
        assert all(stock[k] == 0 for k in recipe["inputs"]), key


def test_buff_sources_and_expiry_cannot_be_extended_on_restart(cfg):
    active = {"resource_id": "neuro_core", "effect_type": "production_multiplier", "effect_value": 1.08,
              "activated_at": NOW.isoformat(), "expires_at": (NOW + timedelta(days=14)).isoformat()}
    for source, expected in (("guide_reward", 1.08), ("player", 1.08), ("skin", 1), ("unknown", 1)):
        user = {"active_resource_buffs": [{**active, "source": source}]}
        assert p.effective_buffs(user, {}, {}, cfg, NOW).output == p.decimal(expected)
        assert p.effective_buffs(user, {}, {}, cfg, NOW + timedelta(days=7)).output == 1
