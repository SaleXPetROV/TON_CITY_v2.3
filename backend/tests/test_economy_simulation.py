"""WP8. Synthetic islands. The real payment helper is exercised against an in-memory collection."""
import asyncio
import csv
import hashlib
import json
import sys
from collections import Counter
from decimal import Decimal
from itertools import product
from pathlib import Path
from random import Random
from types import SimpleNamespace

import pytest
from mongomock_motor import AsyncMongoMockClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.econ.gramcity.config import (
    BOOK, CAP, DAYS, FILLS, G, MAP, PLAYERS, RES, T3_CAP, TAX, WEIGHT, fingerprint, warehouse_spoilage,
)
from tools.econ.gramcity.model import Island, PriceIndex, Scenario, sale_split
from tools.econ.gramcity.study import experiments, simulate, summary


def test_map_and_reproducibility():
    assert MAP["business_stats"] == {"tier1": 397, "tier2": 56, "tier3": 25, "empty": 0}
    assert len(BOOK) == 210 and len(RES) == 21
    cases = [e for e in experiments() if e.group == "matrix"]
    assert {(e.scenario.players, e.scenario.fill, e.scenario.levels) for e in cases} == set(
        product(PLAYERS, FILLS, ("L1", "mixed"))
    )
    assert all(e.horizons == DAYS for e in cases)
    small = next(e for e in experiments() if e.group == "sensitivity")
    assert simulate(small) == simulate(small)
    for exp in cases:
        i = Island(exp.scenario)
        assert i.user_cap <= CAP and i.t3_cap <= T3_CAP
        assert len(i.plots) == min(exp.scenario.players * CAP, (478 * exp.scenario.fill + 50) // 100)


def test_proportional_settlement_matches_backend():
    from core.settlement import settle
    rng = Random(240053)
    for _ in range(500):
        real, bonus = rng.randrange(2_000_000), rng.randrange(1, 2_000_000)
        tax = rng.choice(list(TAX.values()))
        fee = rng.randrange(301)
        cash, promo, commission = sale_split(real, bonus, tax, fee)
        proceeds = Decimal(real + bonus) * (10_000 - tax - fee) / (G * 10_000)
        result = settle({"from_real": real / G, "from_bonus": bonus / G}, proceeds)
        assert (cash, promo) == (round(result.real * G), round(result.bonus * G))
        assert cash + commission <= real and promo <= bonus
        if not real:
            assert cash == 0


@pytest.mark.parametrize("stress", [
    {"players": 100, "fill": 75}, {"levels": "L10", "production": 300, "inputs": 43},
    {"withdrawal_shock": True, "deposit": 0}, {"city_reserve": 7, "food_sink": True},
    {"bonus_attempts": 100, "linked": 20}, {"no_buyers": True},
    {"production": 130, "inputs": 80}, {"vr_supply": 50}, {"demand": 200, "fee_bp": 300},
])
def test_daily_independent_conservation(stress):
    world = Island(Scenario(**stress))
    for _ in range(8):
        prior = world.stock + world.city_stock
        day = world.step()
        for r, flow in day.items():
            lost = sum(flow[k] for k in ("input_used", "upgrade_used", "npc_sink", "buff_sink", "spoilage"))
            assert prior[r] + flow["made"] == world.stock[r] + world.city_stock[r] + lost
            assert flow["input_need"] >= flow["input_used"] >= 0
            assert flow["worked"] <= flow["attempts"]
        for a in world.owners:
            assert a.storage >= sum(q * WEIGHT[r] for r, q in a.goods.items()) >= 0
            assert min(a.goods.values()) >= 0
        data = summary(world)
        assert data["cash_drift_micro"] == data["bonus_drift_micro"] == 0
        assert data["wallet_real"] + data["city_cash"] + data["income"] == pytest.approx(
            data["opening_real"] + data["deposits"] - data["withdrawn"], abs=1e-6
        )
        assert data["bonus_issued"] == pytest.approx(data["wallet_bonus"] + data["burn"], abs=1e-6)
        assert data["income"] == pytest.approx(sum(
            data[k] for k in ("tax", "fees", "withdraw_fees", "repair", "upgrade_cash", "rent")
        ), abs=1e-6)
        if world.s.no_buyers:
            assert data["turnover_real"] == data["turnover_bonus"] == data["made"] == 0
            assert data["income"] == data["withdraw_fees"]
        if not world.s.deposit:
            assert data["deposits"] == 0
        if world.s.city_reserve:
            assert data["city_spend"] <= world.s.city_reserve + data["city_revenue"] + 1e-6
        if world.s.linked == 20:
            assert data["rejected_claims"] == (100_000 - 500) * world.day


def test_warehouse_matches_published_plan_for_one_resource():
    island = Island(Scenario(levels="L1"))
    for qty in (1, 3, 5, 10, 11, 19, 20, 29, 30):
        expected = Counter()
        for a in island.owners:
            r = next(iter(a.goods))
            a.goods[r] = qty
            a.occupied = qty * WEIGHT[r]
            plan = warehouse_spoilage.plan(a.goods, a.storage, 0, warehouse_spoilage.DEFAULTS)
            if plan:
                expected.update(plan["dec"])
        island.flow = {r: Counter() for r in RES}
        island.close_storage()
        assert {r: d["spoilage"] for r, d in island.flow.items() if d["spoilage"]} == expected


def test_only_valid_executions_change_price():
    index = PriceIndex(10_000)
    assert index.close([(20_000, 99, 1, 1, False), (20_000, 99, 2, 1, True),
                        (1_000_000, 99, 2, 3, False), (15_000, 0, 3, 4, False)]) == 10_000
    assert index.estimated and index.rejected == 4
    assert index.close([(10_500, 7, 1, 2, False), (8_000, 3, 2, 4, False)]) == 10_500
    assert not index.estimated
    for _ in range(7):
        index.close([])
    assert index.estimated and index.price == 10_000


def test_empty_chips_and_kits_no_longer_deadlock():
    for bootstrap in (False, True):
        island = Island(Scenario(levels="L1", activity=100, zero_pair=True, bootstrap=bootstrap))
        for _ in range(5):
            island.step()
        assert (island.totals["chips"]["made"] > 0)
        assert (island.totals["repair_kits"]["made"] > 0)


def test_stale_balances_on_simultaneous_debits():
    """100 contenders read the same old row before any update. All write paths use the production CAS."""
    from core.balance import debit_user_split

    async def case():
        db = AsyncMongoMockClient().simulation
        await db.users.insert_one({"id": "p", "balance_ton": 10, "bonus_balance": 2,
                                   "frozen_city_for_tenders": 7000})
        start = asyncio.Event()
        waiting = 0

        async def collide(*args, **kwargs):
            nonlocal waiting
            waiting += 1
            if waiting == 100:
                start.set()
            await start.wait()
            await asyncio.sleep(0)
            return await db.users.find_one_and_update(*args, **kwargs)

        proxy = SimpleNamespace(tender_contracts=db.tender_contracts, businesses=db.businesses, users=SimpleNamespace(find_one=db.users.find_one, find_one_and_update=collide))
        results = await asyncio.wait_for(asyncio.gather(*(
            debit_user_split(proxy, {"id": "p"}, 1, use_bonus=(i % 3 != 0)) for i in range(100)
        )), timeout=10)
        state = await db.users.find_one({"id": "p"})
        assert waiting >= 100
        assert sum(r["ok"] for r in results) == 5
        assert sum(r["from_bonus"] for r in results if r["ok"]) == 2
        assert sum(r["from_real"] for r in results if r["ok"]) == 3
        assert state["balance_ton"] == 7 and state["bonus_balance"] == 0
    asyncio.run(case())


def test_published_results_match_source_and_scope():
    directory = ROOT / "docs/economy_rework/simulation"
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["inputs_sha256"] == fingerprint()
    for file, metadata in manifest["files"].items():
        raw = (directory / file).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == metadata["sha256"]
        assert len(raw.splitlines()) - 1 == metadata["rows"]
    with (directory / "matrix.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 7 * 4 * 6 * 2
    assert all(r["cash_drift_micro"] == r["bonus_drift_micro"] == "0" for r in rows)
    with (directory / "stress.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    by_case = {(r["case"], int(r["day"])): r for r in rows}
    for day in DAYS:
        control, attack = by_case["price_control", day], by_case["price_attack", day]
        assert int(attack["rejected_prices"]) == 4 * len(RES) * day
        assert {k for k in control if control[k] != attack[k]} == {"case", "rejected_prices"}
        assert float(by_case["no_deposits", day]["deposits"]) == 0


def test_city_stock_resold_only_after_a_buy():
    world = Island(Scenario(production=40, city_reserve=25, city_daily=5, activity=90))
    sold = 0
    for _ in range(30):
        before = world.city_stock.copy()
        prior = world.city.real
        spend = world.counters["city_spend"]
        flow = world.step()
        for r, d in flow.items():
            assert d["city_sell"] <= before[r]
            assert world.city_stock[r] == before[r] - d["city_sell"] + d["city_buy"]
            sold += d["city_sell"]
        assert world.counters["city_spend"] - spend <= 5 * G
        assert world.city.real >= 0 and prior >= 0
    assert sold > 0 and world.counters["city_revenue"] > 0


def test_cycle_and_capacity_projection():
    from tools.econ.gramcity.diagnostics import capacity, cycles
    rows = list(cycles())
    # M13: chips are made from first-tier goods, so the second-tier loop through chips is gone; one T1 loop per level
    assert len(rows) == 10
    assert all(r["can_amplify_without_external_goods"] == int(not r["external_inputs"]) for r in rows)
    assert not any("chips" in r["requires"].split(">") for r in rows)
    for row in capacity():
        assert row["applicants_per_slot"] <= 0.85
        assert row["fixed_served"] + row["fixed_unserved"] == row["applicants"]
        assert row["expanded_served"] <= row["slots"]


def test_daily_csv_balances_and_level_sweeps():
    directory = ROOT / "docs/economy_rework/simulation"
    with (directory / "daily.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 30 * len(RES) * 3
    previous = {}
    for row in rows:
        key = (row["case"], row["resource"])
        if key in previous:
            assert previous[key] == (row["start_stock"], row["start_city_stock"])
        opening = int(row["start_stock"]) + int(row["start_city_stock"])
        closing = int(row["end_stock"]) + int(row["city_stock"])
        removed = sum(int(row[k]) for k in ("input_used", "upgrade_used", "npc_sink", "buff_sink", "spoilage"))
        assert opening + int(row["made"]) == closing + removed
        previous[key] = row["end_stock"], row["city_stock"]
    with (directory / "levels.csv").open() as stream:
        levels = list(csv.DictReader(stream))
    assert len(levels) == 630
    assert {(r["type"], int(r["level"]), r["demand"]) for r in levels} == {
        (k, l, d) for k, l in BOOK for d in ("low", "base", "high")
    }
    assert all(not r["marginal_game_days"] for r in levels if float(r["delta_game"]) <= 0)


def test_paired_runs_start_with_the_same_cash_and_other_477_plots():
    chosen = [e for e in experiments() if e.group == "paired"]
    assert len(chosen) == 630
    variants = [e for e in chosen if e.scenario.name in ("paired_base_casino_1", "paired_base_casino_2")]
    low, high = [Island(e.scenario) for e in variants]
    assert low.probe.uid == high.probe.uid and low.probe.real == high.probe.real
    assert low.start == high.start and low.probe.goods == high.probe.goods == {"luck_chip": 0}
    assert [b.recipe for b in low.plots if b.owner is not low.probe] == [
        b.recipe for b in high.plots if b.owner is not high.probe
    ]
    assert len(low.owners) == len(high.owners) == 478
    directory = ROOT / "docs/economy_rework/simulation"
    with (directory / "paired.csv").open() as stream:
        paired = list(csv.DictReader(stream))
    assert len(paired) == 630
    for case in variants:
        _, output = simulate(case)
        row = output["summary"][0]
        expected = next(d for d in paired if d["type"] == row["type"] and int(d["level"]) == row["level"]
                        and d["demand"] == row["demand"])
        assert float(expected["net_real_day"]) == row["net_real_day"]
        assert float(expected["net_game_day"]) == row["net_game_day"]
        if row["level"] == 2:   # H10: the casino's second level now adds output and pays back
            assert float(expected["marginal_game_days"]) > 0 and int(expected["non_growing"]) == 0


def test_published_runs_cover_all_scenarios():
    directory = ROOT / "docs/economy_rework/simulation"
    manifest = json.loads((directory / "manifest.json").read_text())
    cases = list(experiments())
    assert len(cases) == manifest["experiments"]
    assert sum(max(e.horizons) for e in cases) == manifest["island_days"]
    with (directory / "scenarios.csv").open() as stream:
        published = list(csv.DictReader(stream))
    assert [r["name"] for r in published] == [e.scenario.name for e in cases]
    assert len(set(r["name"] for r in published)) == len(cases)
    for name in ("stress", "matrix", "sensitivity", "seeds", "fees", "runs"):
        with (directory / f"{name}.csv").open() as stream:
            for row in csv.DictReader(stream):
                assert row["cash_drift_micro"] == row["bonus_drift_micro"] == "0"

def test_no_seed_goods_no_longer_blocks_second_tier():
    """M13: chips start on first-tier goods, so an empty second tier refills itself within a week."""
    from tools.econ.gramcity.model import WEIGHT
    island = Island(Scenario(levels="L1", activity=100, zero_pair=True))
    chain = "chips repair_kits profit_ton logistics vr_experience nft neurocode".split()
    for owner in island.owners:
        for resource in chain:
            if resource in owner.goods:
                owner.occupied -= WEIGHT[resource] * owner.goods[resource]
                owner.goods[resource] = 0
    for resource in chain:
        island.stock[resource] = island.start[resource] = 0
    island.step()
    assert island.totals["chips"]["made"] > 0
    for _ in range(9):
        island.step()
    assert all(island.totals[r]["made"] > 0 for r in chain)
