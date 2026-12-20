"""Static checks alongside dynamic trajectories. None of these projections edit the game."""
from fractions import Fraction
from math import ceil

from .config import BOOK, COUNTS, G, LEVELS, PLAYERS, PRICE, PRODUCER, RES, SLOTS, TIER
from .study import ratio


def cycles():
    """Enumerate simple directed recipe cycles once, with exact internal resource gain."""
    def follow(path, edges):
        for other in edges[path[-1]]:
            if other == path[0]:
                yield path
            elif other > path[0] and other not in path:
                yield from follow(path + (other,), edges)

    for level in LEVELS:
        recipes = {r: BOOK[PRODUCER[r], level] for r in RES}
        edges = {r: dict(rec.inputs) for r, rec in recipes.items()}
        for r in RES:
            for loop in follow((r,), edges):
                gain = Fraction(1)
                external = set()
                for output, material in zip(loop, loop[1:] + (loop[0],)):
                    gain *= Fraction(recipes[output].units, edges[output][material])
                    external.update(set(edges[output]) - set(loop))
                yield {
                    "level": level, "requires": ">".join(loop + (loop[0],)),
                    "gain_product": round(float(gain), 5), "external_inputs": "/".join(sorted(external)),
                    "can_amplify_without_external_goods": int(not external and gain > 1),
                }


def capacity():
    """H14. One plot per applicant. fixed_* is the rule of the current code (backend/city_expansion.py:
    a block of 478 lots opens at 80% owned, up to the configured maximum). expanded_* keeps the earlier
    hypothesis (copies at 85% occupancy, no cap). Potential output scales with blocks, turnover does not."""
    from city_expansion import plan_capacity
    for players in PLAYERS:
        for fraction in (20, 100):
            applicants = players * fraction // 100
            code = plan_capacity(applicants, slots=len(SLOTS))
            copies = max(1, ceil(applicants / (len(SLOTS) * 0.85)))
            count = copies * len(SLOTS)
            record = {
                "players": players, "request_pct": fraction, "applicants": applicants,
                "fixed_served": code["served"], "fixed_unserved": applicants - code["served"],
                "fixed_blocks": code["blocks"] + 1, "fixed_slots": code["slots"],
                "islands": copies, "slots": count, "applicants_per_slot": ratio(applicants, count),
                "expanded_served": min(applicants, count),
            }
            for tier in (1, 2, 3):
                production = sum(BOOK[k, 1].units * qty for k, qty in COUNTS.items()
                                 if TIER[BOOK[k, 1].output] == tier)
                record[f"potential_T{tier}_L1_units"] = production * copies
            yield record


def materials(resources):
    """H12. No claim that a single user can take all the goods previously sold on the island."""
    daily = {d["resource"]: d for d in resources if d["case"] == "map_10000_100_L1"}
    season = {d["resource"]: d for d in resources if d["case"] == "base" and d["day"] == 365}
    for k in sorted(COUNTS):
        steps = [BOOK[k, level] for level in LEVELS if level > 1]
        for r in sorted(set(step.step_material for step in steps)):
            chain = [b for b in steps if b.step_material == r]
            demand = sum(b.step_units for b in chain)
            divisor = 10 if TIER[r] == 3 else 3
            candidate = sum(ceil(b.step_units / divisor) for b in chain)
            sales = season[r]["p2p"]
            yield {
                "type": k, "tier": TIER[BOOK[k, 1].output], "material": r, "to_L10_qty": demand,
                "cash_only": sum(b.step_cash for b in chain) / G, "materials_at_table": demand * PRICE[r] / G,
                "full_L1_day": COUNTS[PRODUCER[r]] * BOOK[PRODUCER[r], 1].units,
                "actual_L1_day": ratio(daily[r]["made"], daily[r]["day"]),
                "lower_bound_days_all_L1": ratio(demand * daily[r]["day"], daily[r]["made"]),
                "mixed_365_made": season[r]["made"], "mixed_365_sold": sales,
                "days_at_tenth_of_market": ratio(demand * 3650, sales),
                "alternative_qty": candidate, "alternative_days_at_tenth": ratio(candidate * 3650, sales),
            }


def sensitivity(records):
    references = {r["case"]: r for r in records if r["case"].startswith("reference_")}
    for row in records:
        name = row["case"]
        if not name.startswith("reference_"):
            param, delta = name.rsplit("_", 1)
            key = {"fee_bp": "commission", "city_limit": "city"}.get(param, "base")
            ref = references["reference_" + key]
        else:
            ref, delta = row.copy(), "0"
        row["reference_case"] = ref["case"]
        row["delta_pct"] = int(delta)
        for field in ("worked", "upgrades", "city_buy", "turnover_real", "income", "project_net"):
            row["difference_" + field] = round(row[field] - ref[field], 6)
