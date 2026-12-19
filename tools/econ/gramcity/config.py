"""Extract a versioned offline snapshot without booting the server or Mongo client."""
import ast
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import business_config as bc
import city_island
import warehouse_spoilage
from market_maker import DEFAULT_CONFIG as MAKER


def literal(file, name):
    """Importing core would initialize the database. Read named scalar literals only."""
    for node in ast.parse((BACKEND / file).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"{name} missing in {file}")


G = 1_000_000  # integer microGRAM
MAP = city_island.build_city_island()
CITY = G // MAP["city_rate"]
CAP = literal("core/helpers.py", "MAX_BUSINESSES_PER_USER")
T3_CAP = literal("core/helpers.py", "MAX_TIER3_BUSINESSES_PER_USER")
WITHDRAW_BP = round(literal("core/constants.py", "WITHDRAWAL_COMMISSION") * 10_000)
MIN_WITHDRAW = round(literal("core/constants.py", "MIN_WITHDRAWAL") * G)
TRADE_BP = round(literal("core/constants.py", "TRADE_COMMISSION") * 10_000)
RES = tuple(bc.RESOURCE_TYPES)
PRICE = {r: round(bc.RESOURCE_TYPES[r]["base_price"] * CITY) for r in RES}
WEIGHT = {r: bc.get_warehouse_weight(r) for r in RES}
TIER = {r: bc.RESOURCE_TYPES[r]["tier"] for r in RES}
TAX = {r: round(bc.TIER_TAXES[TIER[r]] * 10_000) for r in RES}
SLOTS = {
    c["slot_id"]: bc.BUSINESS_KEY_MAP.get(c["pre_business"], c["pre_business"]) for c in MAP["cells"]
}
PLOT_PRICE = {SLOTS[c["slot_id"]]: round(c["price_ton"] * G) for c in MAP["cells"]}
COUNTS = Counter(SLOTS.values())
LEVELS = range(1, 11)
SEED = 240053
PLAYERS = (100, 500, 1000, 5000, 10000, 50000, 100000)
DAYS = (1, 7, 30, 90, 180, 365)
FILLS = (25, 50, 75, 100)


@dataclass(frozen=True, slots=True)
class Recipe:
    key: str
    level: int
    output: str
    units: int
    inputs: tuple
    capacity: int
    repair: int
    wear_pct: float
    step_cash: int
    step_material: str | None
    step_units: int

    @property
    def cost(self):
        return self.step_cash + self.step_units * PRICE.get(self.step_material, 0)

    @property
    def input_cost(self):
        return sum(PRICE[r] * n for r, n in self.inputs)


def read_recipe(key, level):
    source = bc.BUSINESS_LEVELS[key]
    if any(level not in source[table] for table in ("production", "consumption", "storage")):
        raise ValueError(f"Incomplete recipe {key} {level}")
    output = bc.BUSINESSES[key]["produces"]
    inputs = tuple(bc.get_consumption_breakdown(key, level).items())
    wear_pct = bc.get_daily_wear(key, level) * 100
    step = bc.calculate_upgrade_cost(key, level - 1) if level > 1 else None
    recipe = Recipe(
        key, level, output, bc.get_production(key, level), inputs,
        bc.get_storage_capacity(key, level),
        round(bc.repair_cost_per_pct_city(key, TIER[output], level) * wear_pct * CITY),
        wear_pct, round(step["city"] * CITY) if step else PLOT_PRICE[key],
        step["resource_type"] if step else None, step["resource_amount"] if step else 0,
    )
    if (recipe.units <= 0 or recipe.capacity <= 0 or not inputs
            or any(r not in PRICE or n <= 0 for r, n in inputs)
            or (level > 1 and (not step or step["resource_type"] not in PRICE))
            or recipe.step_cash < 0 or recipe.step_units < 0):
        raise ValueError(f"Invalid recipe {key} {level}")
    return recipe


BOOK = {(k, l): read_recipe(k, l) for k in sorted(COUNTS) for l in LEVELS}
PRODUCER = {BOOK[k, 1].output: k for k in COUNTS}
if set(PRODUCER) != set(RES) or len(PRODUCER) != len(COUNTS) or len(SLOTS) != len(MAP["cells"]):
    raise ValueError("Ambiguous producer or slot id")


def fingerprint():
    data = {
        "recipes": [asdict(r) for r in BOOK.values()], "slots": SLOTS, "map": MAP["version"],
        "caps": (CAP, T3_CAP), "city": CITY, "price": PRICE, "weight": WEIGHT,
        "tier": TIER, "tax": TAX, "fees": (TRADE_BP, WITHDRAW_BP, MIN_WITHDRAW),
        "spoilage": warehouse_spoilage.DEFAULTS, "maker": MAKER,
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def select_slots(n, fill, seed=SEED):
    """Largest remainder stratification, independent of the order of slots in JSON."""
    if n <= 0 or not 1 <= fill <= 100:
        raise ValueError("Invalid population or occupancy")
    target = min(n * CAP, (len(SLOTS) * fill + 50) // 100)
    by_type = {k: sorted(i for i, t in SLOTS.items() if t == k) for k in sorted(COUNTS)}
    qty = {k: target * len(slots) // len(SLOTS) for k, slots in by_type.items()}
    ranked = sorted(qty, key=lambda k: (-(target * COUNTS[k] % len(SLOTS)), k))
    for k in ranked[:target - sum(qty.values())]:
        qty[k] += 1
    rng = Random(seed)
    selected = []
    for k, slots in by_type.items():
        rng.shuffle(slots)
        selected.extend(slots[:qty[k]])
    rng.shuffle(selected)
    # Tier-3 lots come first so the round-robin gives each to a distinct owner.
    selected.sort(key=lambda i: TIER[BOOK[SLOTS[i], 1].output] != 3)
    return selected
