"""Ideal table margins and measured market scenarios, both expressed in game value (CITY).

The legacy day/days/next fields describe an ideal fully sold day. The scenarios
use a published, immutable P2P window. No function here executes a trade.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

from business_config import (BUSINESS_KEY_MAP, BUSINESSES, RESOURCE_TYPES, TIER_TAXES, UPGRADE_COSTS_TABLE, get_consumption_breakdown,
                             get_daily_wear, get_production, repair_cost_per_pct_city)

from city_island import TO_MAP_KEY
from map_config import CITY_BUSINESSES, CITY_CURRENCY
from core.config import BASE_TAX_RATE, TRADE_COMMISSION
from core.market_price_reference import CASES, read_daily, table_city

CITY = float(CITY_CURRENCY["ton_rate"])
_TAX_DEFAULT = TIER_TAXES


def _mapped(btype: str) -> str:
    return BUSINESS_KEY_MAP.get(btype, btype)


async def market_prices_ton(db) -> Dict[str, float]:
    """Published reference if available, otherwise the validated table."""
    tables = await table_city(db)
    report = await read_daily(db)
    return _reference_prices(tables, (report or {}).get("prices", {}))


def _reference_prices(tables, quotes):
    return {r: quotes.get(r, {}).get("price_city", value) / CITY for r, value in tables.items()}


def _rates(settings):
    rates = dict(_TAX_DEFAULT)
    for tier, field in enumerate(("small_business_tax", "medium_business_tax", "large_business_tax"), 1):
        try:
            value = float((settings or {}).get(field)) / 100
        except (TypeError, ValueError, OverflowError):
            continue
        if 0 <= value <= 1:
            rates[tier] = value
    return rates


async def sale_tax_rates(db) -> Dict[int, float]:
    return _rates(await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0}))


def ideal_day(btype: str, level: int, prices: Dict[str, float], taxes: Dict[int, float]) -> Dict[str, Any]:
    """One day of a business in ideal conditions (TON)."""
    m = _mapped(btype)
    cfg = BUSINESSES.get(m) or BUSINESSES.get(btype) or {}
    lvl = max(1, int(level or 1))
    out_res = cfg.get("produces")
    qty = float(get_production(m, lvl) or 0)
    out_tier = int((RESOURCE_TYPES.get(out_res) or {}).get("tier", cfg.get("tier", 1)) or 1)
    tax = float(taxes.get(out_tier, _TAX_DEFAULT.get(out_tier, 0.15)))
    price = float(prices.get(out_res, 0.0))
    gross = qty * price
    inputs = []
    raw = 0.0
    for r, q in (get_consumption_breakdown(m, lvl) or {}).items():
        q = float(q or 0)
        if q <= 0:
            continue
        t = q * float(prices.get(r, 0.0))
        raw += t
        inputs.append({"resource": r, "qty": q, "price_city": round(float(prices.get(r, 0.0)) * CITY, 2), "city": round(t * CITY, 2)})
    wear_pct = float(get_daily_wear(m, lvl) or 0) * 100.0                 # % of durability a day of 3 shifts wears
    per_pct = float(repair_cost_per_pct_city(m, cfg.get("tier", 1), lvl) or 0)
    repair = wear_pct * per_pct / CITY
    profit = gross * (1 - tax) - raw - repair
    return {"level": lvl, "resource": out_res, "qty": qty, "price_city": round(price * CITY, 2),
            "gross_city": round(gross * CITY, 2), "tax_rate": tax, "tax_city": round(gross * tax * CITY, 2),
            "inputs": inputs, "inputs_city": round(raw * CITY, 2),
            "repair_pct": round(wear_pct, 2), "repair_city": round(repair * CITY, 2),
            "profit_city": round(profit * CITY, 2)}


def _days(cost_ton: float, profit_city: float) -> Optional[float]:
    if cost_ton <= 0:
        return 0.0
    if profit_city <= 0:
        return None                                   # never pays back at today's prices
    return round(cost_ton * CITY / profit_city, 1)


def upgrade_cost_ton(btype: str, to_level: int, prices: Dict[str, float]) -> Optional[Dict[str, Any]]:
    """$CITY + the resource (at today's price) of one upgrade step to `to_level` (2…10)."""
    m = _mapped(btype)
    costs = UPGRADE_COSTS_TABLE.get(m) or UPGRADE_COSTS_TABLE.get(btype) or {}
    step = costs.get(to_level) or costs.get(str(to_level))
    if not step:
        return None
    city = float(step.get("city") or 0)
    res, qty = step.get("resource"), float(step.get("qty") or 0)
    res_ton = qty * float(prices.get(res, 0.0)) if res else 0.0
    return {"city": city, "resource": res, "qty": qty, "resource_city": round(res_ton * CITY, 2),
            "total_ton": city / CITY + res_ton}


def _operating_day(btype, level, prices, taxes, observations, case):
    """Estimate throughput from observed input liquidity and cap sales by demand per seller."""
    daily = ideal_day(btype, level, prices, taxes)
    product = daily["resource"]
    resources = [product, *(item["resource"] for item in daily["inputs"])]
    missing = [r for r in resources if observations.get(r, {}).get("estimated", True)]
    if missing:
        return {"status": "insufficient_history", "estimated_resources": missing,
                "profit_city": None, "qty": None, "sold": None}

    utilization = 1.0
    for item in daily["inputs"]:
        available = observations[item["resource"]]["volume_day"][case]
        utilization = min(utilization, available / item["qty"])
    produced = daily["qty"] * utilization
    sold = min(produced, observations[product]["per_seller_day"][case])
    gross = sold * prices[product] * CITY
    tax = gross * daily["tax_rate"]
    # P2P settlement charges the tier levy. The separate trading fee is currently zero.
    fee = gross * TRADE_COMMISSION
    inputs = sum(item["qty"] * prices[item["resource"]] * CITY for item in daily["inputs"]) * utilization
    repair = daily["repair_city"] * utilization
    net = round(gross - tax - fee - inputs - repair, 6)
    if not utilization:
        status = "input_shortage"
    elif not sold:
        status = "no_demand"
    else:
        status = "positive" if net > 0 else "non_positive"
    return {
        "status": status, "estimated_resources": [], "qty": round(produced, 6), "sold": round(sold, 6),
        "utilization": round(utilization, 6), "price_city": round(prices[product] * CITY, 6),
        "gross_city": round(gross, 6), "tax_rate": daily["tax_rate"], "tax_city": round(tax, 6),
        "fee_rate": TRADE_COMMISSION, "fee_city": round(fee, 6), "inputs_city": round(inputs, 6),
        "repair_pct": round(daily["repair_pct"] * utilization, 6), "repair_city": round(repair, 6),
        "profit_city": net,
    }


def _return_days(cost_ton, profit_city):
    if cost_ton is None or profit_city is None or profit_city <= 0:
        return None
    return math.ceil(cost_ton * CITY / profit_city * 10) / 10


def _step(btype, level, day, prices, taxes, observations, case):
    if level >= 10:
        return None
    step = upgrade_cost_ton(btype, level + 1, prices)
    if not step:
        return None
    after = _operating_day(btype, level + 1, prices, taxes, observations, case)
    material = observations.get(step["resource"], {})
    estimated = bool(step["qty"] and material.get("estimated", True))
    supply = material.get("volume_day", {}).get(case, 0)
    material_days = 0 if not step["qty"] else (
        math.ceil(step["qty"] / supply) if supply > 0 and not estimated else None
    )
    extra = None
    if day["profit_city"] is not None and after["profit_city"] is not None:
        extra = round(after["profit_city"] - day["profit_city"], 6)
    # A missing material or non-growing income has no executable marginal payback.
    days = _return_days(step["total_ton"], extra) if material_days is not None else None
    return {
        "level": level + 1, "mode": "extra", "days": days, "marginal_days": days,
        "cost_city": round(step["total_ton"] * CITY, 6), "city": step["city"],
        "resource": step["resource"], "resource_city": step["resource_city"], "qty": step["qty"],
        "material_days_lower_bound": material_days, "material_estimated": estimated,
        "extra_city": extra, "profit_city": after["profit_city"], "day": after,
    }


def _ideal(btype, lvl, invest_ton, tables, taxes):
    day = ideal_day(btype, lvl, tables, taxes)
    out = {"business_type": btype, "level": lvl, "day": day, "invest_city": None, "days": None,
           "conditions": "ideal"}
    if invest_ton is not None:
        out["invest_city"] = round(invest_ton * CITY, 2)
        out["days"] = _days(invest_ton, day["profit_city"])
    if lvl < 10:
        up = upgrade_cost_ton(btype, lvl + 1, tables)
        if up:
            nxt = ideal_day(btype, lvl + 1, tables, taxes)
            extra = round(nxt["profit_city"] - day["profit_city"], 2)
            marginal = _return_days(up["total_ton"], extra)
            total = _return_days(invest_ton + up["total_ton"], nxt["profit_city"]) if invest_ton is not None else None
            # Compatibility: old clients have a separate label for the whole business.
            # The upgrade itself is always described by marginal_days.
            out["next"] = {
                "level": lvl + 1, "cost_city": round(up["total_ton"] * CITY, 2), "city": up["city"],
                "resource": up["resource"], "qty": up["qty"], "resource_city": up["resource_city"],
                "profit_city": nxt["profit_city"], "extra_city": extra, "marginal_days": marginal,
                "full_business_days": total, "days": marginal if marginal is not None else total,
                "mode": "extra" if marginal is not None else "full",
            }
    return out


def _map_cost(btype):
    mapped = _mapped(btype)
    meta = CITY_BUSINESSES.get(TO_MAP_KEY.get(mapped, mapped), {})
    return meta.get("price_ton")


def _replacement_cost(btype, level, level1, prices):
    total = level1
    for target in range(2, level + 1):
        step = upgrade_cost_ton(btype, target, prices)
        if not step:
            return None
        total += step["total_ton"]
    return total


async def for_type(db, btype: str, level: int = 1, invest_ton: Optional[float] = None, *,
                   owned_l1_ton: Optional[float] = None, buyout: bool = False) -> Dict[str, Any]:
    """One view from the same reference date. A purchase quote does not reserve a plot or supplies."""
    lvl = max(1, min(10, int(level or 1)))
    raw = await table_city(db)
    tables = {r: value / CITY for r, value in raw.items()}
    snapshot = await read_daily(db)
    observations = (snapshot or {}).get("prices", {})
    prices = _reference_prices(raw, observations)
    settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    taxes = _rates(settings)
    # Mirrors server.get_business_sale_tax_rate when no settings document exists.
    actual_rates = taxes if settings else dict.fromkeys(taxes, BASE_TAX_RATE)
    cost = invest_ton
    if owned_l1_ton is not None:
        invest_ton = _replacement_cost(btype, lvl, owned_l1_ton, tables)
        cost = _replacement_cost(btype, lvl, owned_l1_ton, prices)
    out = _ideal(btype, lvl, invest_ton, tables, taxes)
    product = out["day"]["resource"]
    quote = observations.get(product, {})
    out["market"] = {
        "as_of": (snapshot or {}).get("_id"), "window_start": (snapshot or {}).get("window_start"),
        "window_end": (snapshot or {}).get("window_end"), "unit": "CITY", "basis": "p2p_game_value",
        "guaranteed": False, "estimated": quote.get("estimated", True), "capped": quote.get("capped", False),
        "price_city": round(prices.get(product, 0) * CITY, 6), "trades": quote.get("trades", 0),
        "volume": quote.get("units", 0),
    }
    out["scenarios"] = {}
    new_cost = _map_cost(btype)
    for case in CASES:
        day = _operating_day(btype, lvl, prices, actual_rates, observations, case)
        new_day = day if lvl == 1 else _operating_day(btype, 1, prices, actual_rates, observations, case)
        scenario = {
            "day": day, "days": _return_days(cost, day["profit_city"]),
            "invest_city": None if cost is None else round(cost * CITY, 6),
            "alternative_l1": {"cost_city": round(new_cost * CITY, 6) if new_cost is not None else None,
                               "profit_city": new_day["profit_city"],
                               "days": _return_days(new_cost, new_day["profit_city"])},
        }
        if not buyout:
            scenario["next"] = _step(btype, lvl, day, prices, actual_rates, observations, case)
        out["scenarios"][case] = scenario
    if buyout:
        for record in (out, *out["scenarios"].values()):
            income = record["day"]["profit_city"]
            record["next"] = {
                "level": 1, "cost_city": record["invest_city"], "city": record["invest_city"],
                "resource": None, "qty": 0, "resource_city": 0, "profit_city": income,
                "extra_city": income, "marginal_days": record["days"], "days": record["days"], "mode": "buyout",
            }
    return out


async def for_business(db, business: Dict[str, Any]) -> Dict[str, Any]:
    """Estimate replacement cost from one cell price and one consistent price table."""
    from core.seizure import seizure_price_breakdown
    try:
        level = int(business.get("level", 1) or 0)
    except (TypeError, ValueError):
        level = 1
    buyout = level <= 0 or bool(business.get("is_zero_business"))
    bd = await seizure_price_breakdown(db, business, 1)
    out = await for_type(db, business.get("business_type"), 1 if buyout else level,
                         owned_l1_ton=bd["level1_ton"], buyout=buyout)
    out["buyout"] = buyout
    return out


def fmt_days(d: Optional[float]) -> str:
    if d is None:
        return "—"
    return f"{math.ceil(d)}"
