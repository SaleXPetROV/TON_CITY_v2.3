"""Reproducible experiments and projections for GRAM CITY, using only in-memory islands."""
from collections import Counter
from dataclasses import dataclass, replace
from itertools import product
from statistics import median

from .config import BOOK, COUNTS, DAYS, FILLS, G, LEVELS, PLAYERS, PRICE, PRODUCER, RES, SEED, SLOTS, TAX, TIER
from .model import BP, Island, Scenario

PAIRED_DAYS = 90  # an upgrade that pays back in 60-120 days needs a horizon of the same order
PAIRED_SEEDS = (0, 7919, 15838, 23757, 31676, 39595)  # six independent environments per paired point
VR_DAYS, VR_WARMUP = 90, 30  # the VR balance is read on days 31-90, after the opening stock has been worked off
VR_SEEDS = PAIRED_SEEDS[:4]  # and summed over four environments, so one queue order does not decide the ratio


@dataclass(frozen=True)
class Experiment:
    group: str
    scenario: Scenario
    horizons: tuple


def experiments(seed=SEED):
    def run(group, name, horizons=(30,), **changes):
        return Experiment(group, Scenario(name=name, seed=seed, **changes), horizons)

    for n, fill, levels in product(PLAYERS, FILLS, ("L1", "mixed")):
        yield run("matrix", f"map_{n}_{fill}_{levels}", DAYS, players=n, fill=fill, levels=levels)
    stress = {
        "base": {}, "no_deposits": {"deposit": 0}, "withdraw_95": {"withdrawal_shock": True},
        "no_deposits_withdraw_95": {"deposit": 0, "withdrawal_shock": True},
        "activity_25": {"activity": 25}, "surplus": {"production": 200},
        "vr_half": {"vr_supply": 50}, "closed_market": {"no_buyers": True},
        "limited_city": {"city_reserve": 25}, "city_exhausted": {"city_reserve": 1},
        "city_resale": {"production": 40, "city_reserve": 25, "city_daily": 5, "activity": 90},
        "price_control": {"floating_price": True},
        "price_attack": {"floating_price": True, "price_attack": True},
        "linked_accounts": {"linked": 20, "bonus_attempts": 100},
        "mass_bonus": {"bonus_attempts": 100},
        "cold_pair": {"zero_pair": True}, "bootstrap_pair": {"zero_pair": True, "bootstrap": True},
        "uncapped": {"production": 300, "inputs": 43}, "capped": {"production": 130, "inputs": 80},
        "rent": {"rent_bp": 10}, "food_buyback": {"food_sink": True, "city_reserve": 25},
        "upgrade_material_tenth": {"upgrade_material": 10},
        "upgrade_cash_minus35": {"upgrade_cost": 65}, "output_x1_6": {"production": 160},
        "warehouse_stock": {"listed": False},  # goods back in the warehouse every night: the old 10% spoilage
    }
    for name, changes in stress.items():
        yield run("stress", name, DAYS, **changes)
    for bp in (0, 100, 200, 300):
        yield run("fees", f"fee_{bp}", (30, 90), fee_bp=bp)
    for name, changes in (
        ("base", {}), ("commission", {"fee_bp": 200}), ("city", {"city_reserve": 25}),
    ):
        yield run("sensitivity", f"reference_{name}", **changes)
    for delta in (-30, -20, -10, 10, 20, 30):
        for param in ("production", "demand", "fee_bp", "city_limit", "upgrade_cost"):
            change = {param: (100 + delta) * (2 if param == "fee_bp" else 1)}
            if param == "city_limit":
                change["city_reserve"] = 25
            yield run("sensitivity", f"{param}_{delta:+d}", **change)
    for label, activity, demand in (("low", 45, 50), ("base", 80, 100), ("high", 100, 150)):
        for level in LEVELS:
            yield run("levels", f"{label}_{level}", (90,), levels=f"L{level}", activity=activity,
                      demand=demand, floating_price=True)
    for level, activity in product((1, 5, 10), (50, 80, 100)):
        for name, changes in (("original", {}), ("output40", {"vr_supply": 140}),
                              ("inputs35", {"vr_inputs": 65}), ("output18", {"vr_supply": 118})):
            yield run("vr", f"vr_{name}_{level}_{activity}", (VR_DAYS,), levels=f"L{level}", activity=activity,
                      **changes)
    for seed_delta in range(1, 5):
        for name, change in (("base", {}), ("more_vr", {"vr_supply": 118}), ("cheaper", {"upgrade_cost": 65})):
            case = run("seeds", f"seed_{name}_{seed_delta}", **change)
            yield replace(case, scenario=replace(case.scenario, seed=seed + seed_delta))


    for label, activity, demand in (("low", 45, 50), ("base", 80, 100), ("high", 100, 150)):
        for k, level in BOOK:
            yield run("paired", f"paired_{label}_{k}_{level}", (PAIRED_DAYS,), activity=activity,
                      demand=demand, floating_price=True, probe_type=k, probe_level=level)


def ratio(a, b):
    return round(a / b, 6) if b else None


def summary(i):
    s, c = i.s, i.counters
    t = Counter()
    for data in i.totals.values():
        t.update(data)
    levels = Counter(p.recipe.level for p in i.plots)
    pnls = [a.pnl_real for a in i.owners]
    turnover = c["turnover_real"] + c["turnover_bonus"]
    idle = t["attempts"] - t["worked"]
    net = c["income"] + c["city_revenue"] - c["city_spend"] - c["infra"]
    record = {
        "case": s.name, "seed": s.seed, "players": s.players, "day": i.day, "fill_target_pct": s.fill,
        "fill_actual_pct": ratio(len(i.plots) * 100, len(SLOTS)), "plots": len(i.plots),
        "owners": len(i.owners), "non_owners": i.visitors, "max_plots": i.user_cap, "max_t3": i.t3_cap,
        "start": s.levels, "end_L1_to_L10": "/".join(str(levels[l]) for l in LEVELS),
        "activity_pct": s.activity, "fee_bp": s.fee_bp,
        "attempts": t["attempts"], "worked": t["worked"], "idle_active_share": ratio(idle, t["attempts"]),
        "idle_all_share": ratio(i.day * len(i.plots) - t["worked"], i.day * len(i.plots)),
        "input_stops": t["scarce"], "cash_stops": t["funds"], "capacity_stops": t["full"],
        "closed_stops": t["closed"], "made": t["made"], "input_need": t["input_need"],
        "input_used": t["input_used"], "missed_inputs": t["input_need"] - t["input_used"],
        "spoilage": t["spoilage"], "stock": sum(i.stock.values()), "buff_sink": t["buff_sink"],
        "npc_sink": t["npc_sink"], "city_buy": t["city_buy"], "city_sell": t["city_sell"],
        "city_stock": sum(i.city_stock.values()), "upgrade_attempts": c["upgrade_attempts"],
        "upgrades": c["upgrades"], "upgrade_units": t["upgrade_used"], "claims": c["claims"],
        "rejected_claims": c["rejected_claims"], "rejected_prices": sum(p.rejected for p in i.index.values()),
        "listed": c["listed"], "unsold_lots": c["unsold_lots"],
        "residual_lot_share": ratio(c["unsold_lots"], c["listed"]),
        "fills": c["fills"], "sellers": len(i.traded), "mean_lot": ratio(turnover, c["fills"] * G),
        "owners_cash_positive": sum(n > 0 for n in pnls), "median_owner_cash": round(median(pnls) / G, 6),
        "net_owners_cash": sum(pnls) / G, "net_owners_bonus": sum(a.pnl_bonus for a in i.owners) / G,
        "wallet_real": (sum(a.real for a in i.owners) + i.cohort.real) / G,
        "wallet_bonus": (sum(a.bonus for a in i.owners) + i.cohort.bonus) / G,
        "opening_real": i.cash_open / G, "city_cash": i.city.real / G, "project_net": net / G,
        "cash_drift_micro": i.cash_check, "bonus_drift_micro": i.bonus_check,
    }
    money = ("turnover_real", "turnover_bonus", "deposits", "withdrawn", "withdraw_fees", "tax", "fees",
             "repair", "upgrade_cash", "rent", "income", "infra", "city_spend", "city_revenue", "city_bonus_spend",
             "bonus_issued", "burn")
    record.update({field: c[field] / G for field in money})
    return record


def resource(i, r, daily=False):
    d = i.flow[r] if daily else i.totals[r]
    required = d["input_need"] + d["upgrade_need"] + d["final_need"]
    fulfilled = d["input_used"] + d["upgrade_used"] + d["buff_sink"]
    p = i.index[r]
    fields = ("planned", "made", "input_need", "input_used", "upgrade_need", "upgrade_used", "final_need",
              "buff_sink", "internal", "p2p", "city_buy", "city_sell", "npc_sink", "spoilage",
              "attempts", "worked", "scarce", "funds", "full", "closed", "wear_pct")
    return {
        "case": i.s.name, "day": i.day, "resource": r, "plots": i.by_type[r],
        **{k: d[k] for k in fields}, "unfilled": required - fulfilled, "fill_share": ratio(fulfilled, required),
        "start_stock": i.opening_stock[r] if daily else i.start[r], "end_stock": i.stock[r],
        "start_city_stock": i.opening_city[r] if daily else 0,
        "city_stock": i.city_stock[r], "avg_exec_price": ratio(d["turnover"], d["p2p"] * G),
        "reference": p.price / G, "estimated": int(p.estimated), "receipts_real": d["receipts_real"] / G,
        "receipts_bonus": d["receipts_bonus"] / G, "inputs": d["input_cost"] / G, "service": d["service"] / G,
    }


def level_stats(i, r):
    k, l = PRODUCER[r], int(i.s.levels[1:])
    b, t = BOOK[k, l], i.totals[r]
    denominator = i.by_type[r] * i.day
    price = ratio(t["turnover"], t["p2p"] * G)
    ideal = b.units * PRICE[r] * (BP - TAX[r]) // BP - b.input_cost - b.repair
    # Opening stock may have been liquidated. Do not extrapolate receipts on more units than produced.
    sales = t["p2p"] + t["city_buy"]
    real = t["receipts_real"] * min(t["made"], sales) // max(1, sales)
    bonus = t["receipts_bonus"] * min(t["made"], sales) // max(1, sales)
    net = real + bonus - t["input_cost"] - t["service"]
    net_real = real - t["input_real"] - t["service_real"]
    return {
        "demand": i.s.name.split("_")[0], "type": k, "tier": TIER[r], "level": l,
        "units": b.units, "raw_inputs": "+".join(f"{n}*{key}" for key, n in b.inputs),
        "base_price": PRICE[r] / G, "sale_tax_pct": TAX[r] / 100, "exec_price": price,
        "exec_attempt_share": ratio(t["worked"], t["attempts"]), "units_sold_day": ratio(sales, denominator),
        "units_made_day": ratio(t["made"], denominator), "raw_day": ratio(t["input_cost"], denominator * G),
        "service_day": ratio(t["service"], denominator * G), "ideal_day": ideal / G,
        "net_real_day": ratio(net_real, denominator * G), "net_game_day": ratio(net, denominator * G),
        "step_cash": b.step_cash / G, "step_item": b.step_material, "step_qty": b.step_units,
        "step_cost": b.cost / G,
    }


def complete_levels(rows):
    indexed = {(r["demand"], r["type"], r["level"]): r for r in rows}
    for r in rows:
        def get(level):
            return indexed[(r["demand"], r["type"], level)]
        level = r["level"]
        previous = get(level - 1) if level > 1 else None
        r["additional_units"] = r["units"] - (previous["units"] if previous else 0)
        base = get(1)
        r["new_L1_days"] = ratio(base["step_cost"], base["net_game_day"]) if base["net_game_day"] > 0 else None
        for scope in ("real", "game"):
            value = f"net_{scope}_day"
            growth = round(r[value] - (previous[value] if previous else 0), 6)
            r[f"delta_{scope}"] = growth
            r[f"marginal_{scope}_days"] = ratio(r["step_cost"], growth) if growth > 0 else None
        r["non_growing"] = int(r["additional_units"] <= 0)


def vr_stats(i, t, days):
    """VR supply and demand on the stabilized window: t sums the flows of days VR_WARMUP+1..VR_DAYS over VR_SEEDS."""
    s = i.s
    level = int(s.levels[1:])
    supply = COUNTS["vr_club"] * BOOK["vr_club", level].units * s.vr_supply / 100
    demand = sum(count * ((n * (s.vr_inputs if k in ("dex", "arena") else 100) + 99) // 100)
                 for k, count in COUNTS.items() for r, n in BOOK[k, level].inputs if r == "vr_experience")
    return {
        "case": s.name, "level": level, "activity_pct": s.activity, "supply_day": round(supply, 4),
        "demand_day": demand, "table_ratio": ratio(supply, demand), "window": f"{VR_WARMUP + 1}-{VR_DAYS}",
        "seeds": len(VR_SEEDS), "offered_day": ratio(t["planned"], days),
        "made_day": ratio(t["made"], days), "needed_day": ratio(t["input_need"], days),
        "matched_day": ratio(t["input_used"], days), "run_ratio": ratio(t["made"], t["input_need"]),
        "demand_served": ratio(t["input_used"], t["input_need"]), "spoilage": t["spoilage"],
    }


def one_plot(i):
    """Same other 477 lots, ownership, seed, starting cash and zero goods in every pair."""
    s, a = i.s, i.probe
    rec = BOOK[s.probe_type, s.probe_level]
    return {
        "demand": s.name.split("_")[1], "type": rec.key, "tier": TIER[rec.output], "level": rec.level,
        "owner": a.uid, "units": rec.units, "end_stock": a.goods[rec.output],
        "net_real_day": ratio(a.pnl_real, G * i.day),
        "net_game_day": ratio(a.pnl_real + a.pnl_bonus, G * i.day), "step_cost": rec.cost / G,
    }


def simulate(exp):
    if exp.group == "paired":
        rows = []
        for offset in PAIRED_SEEDS:
            i = Island(replace(exp.scenario, seed=exp.scenario.seed + offset))
            for _ in range(max(exp.horizons)):
                i.step()
            rows.append(one_plot(i))
        # Common environments for every level; the mean over seeds removes queue-order noise between levels.
        row = dict(rows[0])
        for key in ("end_stock", "net_real_day", "net_game_day"):
            row[key] = round(sum(r[key] for r in rows) / len(rows), 6)
        row["seeds"] = len(rows)
        return exp.group, {"summary": [row]}
    if exp.group == "vr":
        window, summaries = Counter(), []
        for offset in VR_SEEDS:
            i = Island(replace(exp.scenario, seed=exp.scenario.seed + offset))
            for day in range(1, VR_DAYS + 1):
                i.step()
                if day == VR_WARMUP:
                    opening = Counter(i.totals["vr_experience"])
            window.update(i.totals["vr_experience"])
            window.subtract(opening)
            summaries.append(summary(i))
        days = (VR_DAYS - VR_WARMUP) * len(VR_SEEDS)
        return exp.group, {"summary": summaries[:1], "vr": [vr_stats(i, window, days)]}
    i = Island(exp.scenario)
    data = {"summary": [], "resources": [], "daily": [], "levels": [], "vr": []}
    for day in range(1, max(exp.horizons) + 1):
        i.step()
        if exp.group == "stress" and i.s.name in ("base", "limited_city", "city_resale") and day <= 30:
            data["daily"].extend(resource(i, r, daily=True) for r in RES)
        if day in exp.horizons:
            data["summary"].append(summary(i))
            if exp.group == "stress" and day in (30, 365):
                data["resources"].extend(resource(i, r) for r in RES)
            if exp.group == "matrix" and day == 30:
                data["resources"].extend(resource(i, r) for r in RES)
    if exp.group == "levels":
        data["levels"].extend(level_stats(i, r) for r in RES)
    return exp.group, data
