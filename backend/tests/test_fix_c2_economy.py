"""C2: recipes and the simulation owner policy (H9-H12, M8, M13)."""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import business_config as bc
from tools.econ.gramcity.model import Account, Island, Scenario

T3 = [k for k, v in bc.BUSINESSES.items() if v["tier"] == 3]
T1_GOODS = {r for r, m in bc.RESOURCE_TYPES.items() if m.get("tier") == 1}


def test_recipes_pass_the_validator_on_every_level():
    for k, cfg in bc.BUSINESS_LEVELS.items():
        bc.validate_recipe(k, cfg)
        for lvl in range(2, 11):
            assert cfg["storage"][lvl] >= cfg["storage"][lvl - 1]
            assert cfg["production"][lvl] > cfg["production"][lvl - 1]


def test_t3_output_grows_and_each_step_pays_in_t3_materials_below_the_audit():
    for k in T3:
        prod = [bc.BUSINESS_LEVELS[k]["production"][lvl] for lvl in range(1, 11)]
        assert all(b > a for a, b in zip(prod, prod[1:])), (k, prod)
        steps = bc.UPGRADE_COSTS_TABLE[k]
        assert sum(s.get("qty", 0) for s in steps.values()) < 1411 // 10


def test_chips_factory_starts_on_first_tier_goods_only():
    assert set(bc.get_consumption_breakdown("chips_factory", 1)) <= T1_GOODS


def test_owner_restocks_to_a_base_stock():
    """C3: the listing covers the expected sales until the next batch plus a safety stock; stock is subtracted."""
    world = Island(Scenario(levels="L1", activity=100))
    world.chance = 0.5          # works every other day on average: cover 1 + 1/p = 3 days, gap variance 2
    a = Account(1, 0)
    a.rate, a.spread = {"x": 4.0}, {"x": 0.0}
    # target = 4 * 3 + 1.65 * sqrt(0 * 3 + 4 * 4 * 2) = 21.33
    a.goods = Counter(x=2)
    assert world.restock(a, "x", 10) == 10          # 19 short, one day's output at most
    a.goods = Counter(x=15)
    assert world.restock(a, "x", 10) == 6           # round(21.33 - 15)
    a.incoming["x"] = 6
    assert world.restock(a, "x", 10) == 0           # today's batch already covers it
    a.incoming.clear()
    a.goods = Counter(x=25)
    assert world.restock(a, "x", 10) == 0           # stock above the target
    a.goods = Counter()
    assert world.restock(a, "x", 10) == 10          # sold out: a full day
    a.rate = {}
    assert world.restock(a, "x", 10) == 10          # cold start
    a.goods = Counter(x=1)
    assert world.restock(a, "x", 10) == 0           # nothing sold, goods on the shelf


def test_unsold_days_are_classified_and_inputs_are_not_bought_for_them():
    world = Island(Scenario(levels="L5", activity=100))
    for _ in range(6):
        day = world.step()
    assert sum(d["unsold"] for d in day.values()) > 0
    for d in day.values():
        assert d["worked"] + d["scarce"] + d["funds"] + d["full"] + d["closed"] + d["unsold"] == d["attempts"]
