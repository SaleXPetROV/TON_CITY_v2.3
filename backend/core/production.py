"""Minute production. All inventory changes are integral micro-resources.

The fractional part of a micro-resource is a numerator with denominator
DAY_US. Storing both input and output remainders avoids per-minute drift.
Legacy resources stay numeric for all existing inventory consumers.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Optional

import business_config as bc
import skin_perks
from core import warehouse
from core.business_rules import SHIFT_DURATION_HOURS
from core.dtutils import to_aware
from core.effects import MAX_ACTIVE, TIMED, leave_penalty_mult

MICRO = 1_000_000
DAY_US = 86_400 * MICRO
MINUTE_US = 60 * MICRO
MAX_CATCHUP_US = SHIFT_DURATION_HOURS * 3600 * MICRO
ONE = Decimal(1)
ZERO = Decimal(0)
SCHEMA = 1
# M11 stacking caps, enforced by default. GRAM_PRODUCTION_CAPS=shadow (explicit
# opt-out for a dry comparison) keeps the uncapped stack and only counts the
# differences in production_runs.cap_differences.
MAX_OUTPUT = Decimal("1.30")
MIN_INPUT = Decimal("0.80")
MAX_CRIT = Decimal("0.10")


def caps_enforced() -> bool:
    return os.getenv("GRAM_PRODUCTION_CAPS", "enforce").strip().lower() != "shadow"


def decimal(value) -> Decimal:
    n = Decimal(str(value))
    if not n.is_finite() or n < 0:
        raise ValueError("invalid_resource_amount")
    return n


def amount(micros: int) -> Decimal:
    return Decimal(micros).scaleb(-6)


def available(stock: dict, key: str) -> int:
    return int(decimal(stock.get(key, 0) or 0) * MICRO)


def move(stock: dict, key: str, micros: int):
    """Preserve existing sub-micro dust, refuse negative or lossy writes."""
    value = decimal(stock.get(key, 0) or 0) + amount(micros)
    if value < 0 or abs(Decimal(str(float(value))) - value) >= Decimal("1e-12"):
        raise ValueError("inventory_precision_conflict")
    stock[key] = float(value)


def micros_elapsed(business: dict, now: datetime, *, wear=False) -> int:
    anchor = (business.get("last_wear_update") if wear else None) or business.get("last_tick") or business.get("last_collection")
    start = to_aware(anchor) or now - timedelta(minutes=1)
    shift = to_aware(business.get("shift_started_at"))
    if shift and shift > start:
        start = shift
    return min(MAX_CATCHUP_US, max(0, (now - start) // timedelta(microseconds=1)))


def effect_configuration(districts: Optional[dict] = None, *, enforce: Optional[bool] = None) -> dict:
    """The part of the run configuration that effective_buffs/patron_buff read."""
    from routes.buffs import RESOURCE_BUFFS

    return {
        "districts": {str(k): v for k, v in (districts or {}).items()},
        "enforce_caps": caps_enforced() if enforce is None else bool(enforce),
        "caps": [str(MAX_OUTPUT), str(MIN_INPUT), str(MAX_CRIT)],
        "boosts": {k: {field: v[field] for field in ("effect_type", "effect_value", "duration_days")}
                   for k, v in RESOURCE_BUFFS.items()},
        "patron_buffs": {k: dict(v["effect"]) for k, v in bc.TIER3_BUFFS.items()},
    }


def configuration(districts: dict, auto_delivery: bool, *, enforce: Optional[bool] = None) -> dict:
    """Freeze recipes and effective local overrides once for the entire run."""
    recipes = {}
    for key, levels in bc.BUSINESS_LEVELS.items():
        business = bc.BUSINESSES[key]
        for level in levels["production"]:
            inputs = bc.get_consumption_breakdown(key, level)
            output = business["produces"]
            if output not in bc.RESOURCE_TYPES or any(k not in bc.RESOURCE_TYPES for k in inputs):
                raise ValueError("unknown_resource_in_recipe")
            recipes[f"{key}:{level}"] = {
                "inputs": dict(inputs), "produces": output, "output": bc.get_production(key, level),
                "wear": bc.get_daily_wear(key, level), "tier": business["tier"],
            }
    cfg = {
        "schema": SCHEMA, "recipes": recipes, "auto_delivery": auto_delivery,
        **effect_configuration(districts, enforce=enforce),
        "prices": {key: value["base_price"] for key, value in bc.RESOURCE_TYPES.items()},
    }
    encoded = json.dumps(cfg, allow_nan=False, sort_keys=True, separators=(",", ":"))
    cfg["version"] = hashlib.sha256(encoded.encode()).hexdigest()
    return cfg


def recipe_for(business, cfg):
    key = business.get("business_type")
    canonical = bc.BUSINESS_KEY_MAP.get(key, key)
    level = int(business.get("level", 1) or 1)
    return cfg["recipes"].get(f"{canonical}:{level}")


def patron_buff(business, contract, patron, cfg, now):
    if patron and (patron.get("on_sale") or patron.get("status") == "on_sale"):
        return {}
    effects = cfg["patron_buffs"]
    active = contract and contract.get("status") == "active" and (
        not contract.get("expires_at") or (to_aware(contract["expires_at"]) or now) > now
    )
    key = business.get("contract_buff") if active else None
    if key not in effects:
        key = (patron or {}).get("patron_buff")
    return {"id": key, "effect": effects[key]} if key in effects else {}


@dataclass(frozen=True)
class Effects:
    output: Decimal = ONE
    inputs: Decimal = ONE
    crit: Decimal = ZERO
    wear: Decimal = ONE
    free: Decimal = ZERO
    expires_at: Optional[str] = None
    penalty: Decimal = ONE            # left an alliance: applied to the output after the cap

    def output_in_force(self, enforce):
        return (min(self.output, MAX_OUTPUT) if enforce else self.output) * self.penalty


def effective_buffs(user, business, patron, cfg, now):
    """One validated entry per T3 resource and one placed, owned skin."""
    boosts = cfg["boosts"]
    seen = set()
    expires = []
    slots = MAX_ACTIVE - sum((to_aware(user.get(f)) or now) > now for f in TIMED.values())
    live = []
    for entry in user.get("active_resource_buffs") or ():
        if not isinstance(entry, dict) or entry.get("active") is False or entry.get("source") not in (None, "player", "guide_reward"):
            continue
        key = entry.get("resource_id")
        if not key:  # pre-catalog documents recorded just the effect name and value
            key = next((k for k, v in boosts.items() if v["effect_type"] == entry.get("effect_type")), None)
        if key not in boosts or key in seen or len(seen) >= slots:
            continue
        definition = boosts[key]
        if definition["effect_type"] != entry.get("effect_type") or entry.get("effect_value") != definition["effect_value"]:
            continue
        start = to_aware(entry.get("activated_at"))
        end = to_aware(entry.get("expires_at"))
        if not end or end <= now or (start and start > now):
            continue
        duration = timedelta(days=definition["duration_days"])
        if start:
            end = min(end, start + duration)
        if end <= now or end - now > duration:
            continue
        seen.add(key)
        expires.append(end)
        live.append(definition)

    patron = patron.get("effect") or {}
    producer = decimal((user.get("alliance_effects") or {}).get("production_multiplier") or 1)
    costs = wear = ONE
    crit = free = ZERO
    for boost in live + skin_perks.skin_buffs(user, business) + [patron]:
        kind = boost.get("effect_type", boost.get("type"))
        if not kind:
            continue
        value = decimal(boost.get("effect_value", boost.get("value")))
        if kind == "production_multiplier":
            producer *= value
        elif kind == "consumption_multiplier":
            costs *= value
        elif kind == "crit_chance_bonus":
            # Preserve the old independent patron roll, combine skin + T3.
            crit = (ONE - (ONE - crit) * (ONE - value)) if boost is patron else crit + value
        elif kind == "free_cycle_chance":
            free = value
        elif kind == "wear_reduction":
            wear *= value
    district = str(business.get("district_id") or 0)
    producer *= decimal(cfg["districts"].get(district, 1))
    # Strongest legal stack is war_protocol and a single maximum-strength skin.
    min_wear = decimal(boosts["war_protocol"]["effect_value"]) * (ONE - decimal(skin_perks.MAX_PCT) / 100)
    return Effects(producer, costs, min(crit, ONE), min(ONE, max(wear, min_wear)), min(free, ONE),
                   min(expires).isoformat() if expires else None, decimal(leave_penalty_mult(user, now)))


def _hit(seed, business_id, kind, chance):
    if not chance:
        return False
    value = hmac.digest(seed.encode(), f"{kind}:{business_id}".encode(), "sha256")
    return int.from_bytes(value[:8], "big") < chance * 2**64


def modifiers(effects, seed, business_id, *, capped):
    """Stable rolls on a retried transaction or recovered lease."""
    chance = min(effects.crit, MAX_CRIT) if capped else effects.crit
    out = effects.output * (2 if _hit(seed, business_id, "crit", chance) else 1)
    cost = ZERO if _hit(seed, business_id, "free", effects.free) else effects.inputs
    if capped:
        out, cost = min(out, MAX_OUTPUT), max(cost, MIN_INPUT)
    return out * effects.penalty, cost, chance


def summary(effects, enforce):
    """What the player sees: the stacked multipliers, the value in force and
    which cap cut it. Rolls (critical / free cycle) are reported separately."""
    caps = {"output": MAX_OUTPUT, "inputs": MIN_INPUT, "critical_chance": MAX_CRIT}
    raw = {"output": effects.output, "inputs": effects.inputs, "critical_chance": effects.crit}
    final = dict(raw)
    if enforce:
        final = {"output": min(raw["output"], MAX_OUTPUT), "inputs": max(raw["inputs"], MIN_INPUT),
                 "critical_chance": min(raw["critical_chance"], MAX_CRIT)}
    return {
        "stack": {k: float(v * effects.penalty if k == "output" else v) for k, v in final.items()},
        "uncapped": {k: float(v) for k, v in raw.items()},
        "limited": sorted(k for k in caps if final[k] != raw[k]),
        "caps": {k: float(v) for k, v in caps.items()},
        "caps_applied": bool(enforce),
        "wear": float(effects.wear),
        "next_expiry": effects.expires_at,
    }


def preview(user, business, patron_effect=None, *, districts=None, now=None, cfg=None):
    """Live summary for the business API (same rules as the tick)."""
    cfg = cfg or effect_configuration(districts)
    try:
        effects = effective_buffs(user or {}, business, patron_effect or {}, cfg, now or datetime.now(timezone.utc))
    except (ArithmeticError, ValueError, TypeError, KeyError):
        return None  # a malformed buff never hides the business; the tick refuses it too
    return summary(effects, cfg["enforce_caps"])


def calculate_effective_wear(business, effects, config_version, now, *, shortage=False):
    """Return remaining durability. The same modifier covers base and idle wear."""
    recipe = recipe_for(business, config_version)
    current = decimal(business.get("durability", 100))
    if not recipe:
        return float(current)
    elapsed = micros_elapsed(business, now, wear=True)
    daily = decimal(recipe["wear"]) * 100
    reduction = daily * effects.wear * elapsed / DAY_US
    if shortage:
        reduction *= Decimal("1.5")
    return float(max(ZERO, current - reduction))


@dataclass(frozen=True)
class Cycle:
    produced: int
    consumed: dict
    carry: dict
    input_carry: dict
    reason: Optional[str] = None
    partial: bool = False


def _carry(values, resource):
    residue = (values or {}).get(resource, 0)
    if not isinstance(residue, int) or not 0 <= residue < DAY_US:
        raise ValueError("invalid_production_carry")
    return residue


def _rate(daily, multiplier):
    return int((decimal(daily) * multiplier * MICRO).to_integral_value(rounding=ROUND_HALF_EVEN))


def plan_cycle(business, stock, recipe, elapsed, out_mult, input_mult, capacity, listed=0):
    """Preview a full or proportional interval without mutating caller state."""
    resource = recipe["produces"]
    out_carry = dict(business.get("production_carry") or {})
    input_carry = dict(business.get("consumption_carry") or {})
    def idle(reason):
        return Cycle(0, {}, out_carry, input_carry, reason)

    before = warehouse.used_by_resources(stock) + listed
    if before >= capacity:
        return idle("storage_full")
    output = _rate(recipe["output"], out_mult)
    if output <= 0 or elapsed <= 0:
        return idle("no_output")
    inputs = {k: _rate(v, input_mult) for k, v in recipe["inputs"].items() if v > 0}
    duration = elapsed
    # Rescale all entries by the SAME available duration. Ceiling at most one
    # microsecond prevents inventing a missing micro-unit on an exact boundary.
    for key, rate in inputs.items():
        if rate <= 0:
            continue
        limit = available(stock, key) * DAY_US - _carry(input_carry, key)
        duration = min(duration, (limit + rate - 1) // rate)
    if duration <= 0:
        return idle("no_resources")
    qty, remainder = divmod(_carry(out_carry, resource) + output * duration, DAY_US)
    if qty <= 0:
        return idle("no_resources" if duration < elapsed else "no_output")
    charges, rest = {}, {}
    after = dict(stock)
    for key, rate in inputs.items():
        if not rate:
            continue
        units, residue = divmod(_carry(input_carry, key) + rate * duration, DAY_US)
        if units <= 0 or units > available(stock, key):
            return idle("no_resources")
        charges[key], rest[key] = units, residue
        move(after, key, -units)
    move(after, resource, qty)
    # Check the result, including fractional stock crossing a whole-unit
    # boundary. Retain the existing whole-slot incoming reservation rule.
    weight = bc.get_warehouse_weight(resource)
    if (warehouse.used_by_resources(after) + listed > capacity or
            before + (qty * weight + MICRO - 1) // MICRO > capacity):
        return idle("storage_full")
    out_carry[resource] = remainder
    input_carry.update(rest)
    return Cycle(qty, charges, out_carry, input_carry, partial=duration < elapsed)


def apply_cycle(stock, resource, cycle):
    for key, units in cycle.consumed.items():
        move(stock, key, -units)
    if cycle.produced:
        move(stock, resource, cycle.produced)
