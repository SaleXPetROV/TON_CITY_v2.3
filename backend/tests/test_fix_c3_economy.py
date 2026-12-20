"""C3: the simulation follows warehouse_spoilage (lots on the market never spoil) and keeps VR in its corridor."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import business_config as bc
from tools.econ.gramcity.model import Island, Scenario


def _spoiled(listed):
    world = Island(Scenario(levels="L1", activity=80, listed=listed))
    for _ in range(5):
        world.step()
    return sum(d["spoilage"] for d in world.totals.values())


def test_listed_goods_do_not_spoil_but_warehouse_goods_do():
    assert _spoiled(True) == 0
    assert _spoiled(False) > 0


def test_vr_table_keeps_a_reserve_below_ten_percent():
    slots = {"vr_club": 8, "dex": 3, "logistics_hub": 8}
    for level in range(1, 11):
        supply = slots["vr_club"] * bc.get_production("vr_club", level)
        demand = sum(n * bc.get_consumption_breakdown(k, level).get("vr_experience", 0) for k, n in slots.items())
        assert 1.05 <= supply / demand <= 1.10, (level, supply, demand)
