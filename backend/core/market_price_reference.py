"""M17. Daily P2P observations for estimates. They never price or settle an order."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from typing import Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from business_config import RESOURCE_TYPES
from core.dtutils import to_aware, utcnow

VERSION = 1
QUANTUM = Decimal("0.000001")  # CITY, as in market_trades.price_city
CASES = ("conservative", "base", "high")
SYSTEM = {"city_market", "gram city", "admin", "system", "npc"}
FIELDS = {k: 1 for k in (
    "id", "resource", "ts", "source", "linked", "buyer_id", "seller_id", "buyer_group", "seller_group",
    "units", "total_city", "price_city", "status", "reversed", "refunded", "tutorial", "is_city_market",
)}


@dataclass(frozen=True)
class Policy:
    window_days: int = 7
    min_units: int = 5
    min_parties: int = 2
    daily_limit_pct: int = 5

    @classmethod
    def from_settings(cls, doc):
        values = {}
        for key, low, high in (("window_days", 7, 14), ("min_units", 5, 1_000_000),
                               ("min_parties", 2, 1000), ("daily_limit_pct", 1, 10)):
            value = (doc or {}).get(key)
            if type(value) is int and low <= value <= high:
                values[key] = value
        return cls(**values)


def _positive(value):
    try:
        n = Decimal(str(value))
        if n.is_finite() and QUANTUM <= n <= Decimal("9223372036854775"):
            return n
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None


async def table_city(db):
    doc = await db.market_prices.find_one({"type": "current"}, {"_id": 0, "prices": 1})
    if not doc:
        doc = await db.admin_settings.find_one({"type": "market_prices"}, {"_id": 0, "prices": 1})
    stored = (doc or {}).get("prices")
    stored = stored if isinstance(stored, dict) else {}
    return {r: float(_positive(stored.get(r)) or Decimal(str(meta["base_price"])))
            for r, meta in RESOURCE_TYPES.items() if not r.endswith("_tutorial")}


def _day(now):
    current = to_aware(now) if now is not None else utcnow()
    if current is None:
        raise ValueError("invalid_reference_date")
    return current.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def _participant(value):
    if type(value) not in (str, int):
        return None
    ident = str(value).strip().casefold()
    return ident if ident and ident not in SYSTEM else None


def _execution(row, base):
    # The analytics journal contains settled deals. Old backfills hardcoded linked=False.
    if (row.get("source") != "p2p" or row.get("linked") is not False
            or str(row.get("id", "")).startswith("bf-")
            or row.get("status") not in (None, "completed", "settled", "executed", "filled")
            or any(row.get(k) for k in ("reversed", "refunded", "tutorial", "is_city_market"))):
        return None
    buyer, seller = (_participant(row.get(k)) for k in ("buyer_id", "seller_id"))
    if not buyer or not seller or buyer == seller:
        return None
    if row.get("buyer_group") and row["buyer_group"] == row.get("seller_group"):
        return None
    qty, total = _positive(row.get("units")), _positive(row.get("total_city"))
    if not total or not qty or qty != qty.to_integral_value():
        return None
    price = total / qty
    if not base / 2 <= price <= base * 2:
        return None
    if "price_city" in row:
        observed = _positive(row["price_city"])
        if not observed or abs(price - observed) > QUANTUM:
            return None
    return buyer, seller, int(qty), price.quantize(QUANTUM)


def _quartiles(observations):
    """Nearest-rank percentiles. Days without trades contribute zero, including to demand."""
    ordered = sorted(observations)
    return {name: round(ordered[(i * len(ordered) - 1) // 4], 6)
            for i, name in enumerate(CASES, 1)}


class _Window:
    def __init__(self, base, policy):
        self.base = Decimal(str(base))
        self.volume = Counter()
        self.days = [Counter() for _ in range(policy.window_days)]
        self.buyers = set()
        self.sellers = set()
        self.trades = 0

    def add(self, trade, day):
        buyer, seller, qty, price = trade
        self.volume[price] += qty
        self.days[day][seller] += qty
        self.buyers.add(buyer)
        self.sellers.add(seller)
        self.trades += 1

    def quote(self, previous, policy):
        units = sum(self.volume.values())
        estimated = (units < policy.min_units or len(self.buyers) < policy.min_parties
                     or len(self.sellers) < policy.min_parties)
        target = self.base
        if not estimated:
            cumulative = 0
            for price, weight in sorted(self.volume.items()):
                cumulative += weight
                if cumulative * 2 >= units:
                    target = price
                    break
        anchor = _positive(previous) or self.base
        limit = Decimal(policy.daily_limit_pct) / 100
        lower = (anchor * (1 - limit)).quantize(QUANTUM, rounding=ROUND_CEILING)
        upper = (anchor * (1 + limit)).quantize(QUANTUM, rounding=ROUND_FLOOR)
        reference = min(upper, max(lower, target))
        daily = [sum(v.values()) for v in self.days]
        sold = [n / len(v) if v else 0 for n, v in zip(daily, self.days)]
        return {
            "price_city": float(reference), "base_city": float(self.base),
            "median_city": None if estimated else float(target),
            "estimated": estimated, "capped": reference != target,
            "units": units, "trades": self.trades, "buyers": len(self.buyers), "sellers": len(self.sellers),
            "volume_day": _quartiles(daily), "per_seller_day": _quartiles(sold),
        }


async def calculate_daily(db, now: Optional[datetime] = None):
    """Stream the last 7–14 completed UTC days once, never the trading tape or open orders."""
    end = _day(now)
    policy = Policy.from_settings(await db.admin_settings.find_one({"type": "market_price_reference"}))
    start = end - timedelta(days=policy.window_days)
    previous = await db.market_price_daily.find_one(
        {"_id": (end - timedelta(days=1)).date().isoformat(), "version": VERSION}, {"prices": 1})
    anchors = (previous or {}).get("prices") or {}
    windows = {r: _Window(base, policy) for r, base in (await table_city(db)).items()}
    # market_analytics writes ISO UTC strings. Also accept historical BSON UTC dates.
    query = {"source": "p2p", "linked": False, "$or": [
        {"ts": {"$gte": start.isoformat(), "$lt": end.isoformat()}},
        {"ts": {"$gte": start, "$lt": end}},
    ]}
    seen = set()
    filtered = 0
    async for row in db.market_trades.find(query, FIELDS).batch_size(512):
        ident = str(row.get("id") or row["_id"])
        resource = row.get("resource")
        window = windows.get(resource) if isinstance(resource, str) else None
        stamp = to_aware(row.get("ts"))
        trade = _execution(row, window.base) if window and ident not in seen else None
        if not trade or stamp is None or not start <= stamp < end:
            filtered += 1
            continue
        seen.add(ident)
        window.add(trade, (stamp - start).days)
    prices = {r: w.quote((anchors.get(r) or {}).get("price_city"), policy) for r, w in windows.items()}
    return {"_id": end.date().isoformat(), "version": VERSION, "window_start": start.isoformat(),
            "window_end": end.isoformat(), "policy": asdict(policy), "prices": prices, "filtered": filtered}


async def publish_daily(db, now: Optional[datetime] = None):
    """Leader job. Freeze one aggregate per UTC date, including on retries and concurrent starts."""
    end = _day(now)
    key = {"_id": end.date().isoformat()}
    existing = await db.market_price_daily.find_one(key)
    if existing is not None:
        return existing
    report = await calculate_daily(db, end)
    try:
        return await db.market_price_daily.find_one_and_update(
            key, {"$setOnInsert": report}, upsert=True, return_document=ReturnDocument.AFTER)
    except DuplicateKeyError:
        saved = await db.market_price_daily.find_one(key)
        if saved is None:
            raise
        return saved


async def read_daily(db, now: Optional[datetime] = None):
    """A public estimate never triggers a historical scan, creates a document or uses a stale day."""
    key = _day(now).date().isoformat()
    return await db.market_price_daily.find_one({"_id": key, "version": VERSION})
