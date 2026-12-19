"""M17. Exercise the real read helpers on a mock DB, without the HTTP server or external jobs."""
import asyncio
from datetime import datetime, timedelta, timezone

from mongomock_motor import AsyncMongoMockClient

from business_config import RESOURCE_TYPES

NOW = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)
DAY = NOW.replace(hour=0)


def test_tick_seeds_prices_without_replacing_manual_or_existing_prices():
    from core import production_tick

    async def go():
        db = AsyncMongoMockClient().simulation
        await production_tick.run_tick(db, now=NOW)
        initial = await db.market_prices.find_one({"type": "current"})
        assert initial["prices"]["energy"] == RESOURCE_TYPES["energy"]["base_price"]
        for minute, flag in enumerate((True, False), 1):
            values = {"prices": {"energy": 3.49}, "admin_override": flag, "updated_at": "custom"}
            await db.market_prices.update_one({"type": "current"}, {"$set": values})
            await production_tick.run_tick(db, now=NOW + timedelta(minutes=minute))
            assert await db.market_prices.find_one({"type": "current"}, {"_id": 0, "type": 0}) == values
        assert await db.market_prices.count_documents({"type": "current"}) == 1
    asyncio.run(go())


def execution(ident, price=3, units=5, **overrides):
    return {"id": ident, "source": "p2p", "resource": "energy", "linked": False,
            "units": units, "total_city": units * price, "price_city": price,
            "buyer_id": f"buyer-{ident}", "seller_id": f"seller-{ident}",
            "ts": (DAY - timedelta(hours=5)).isoformat(), **overrides}


def test_median_uses_quantity_and_utc_day_with_mixed_timestamp_storage():
    from core import market_price_reference as ref

    async def go():
        db = AsyncMongoMockClient().simulation
        await db.market_trades.insert_many([
            execution("opening", 3.08, 7, ts=(DAY - timedelta(days=7)).isoformat()),
            execution("a", 3.02, 1, ts=DAY - timedelta(minutes=5)),
            execution("b", 3.03, 1, ts=(DAY - timedelta(hours=4)).isoformat().replace("+00:00", "Z")),
            execution("prior", 4, 1000, ts=(DAY - timedelta(days=7, seconds=1)).isoformat()),
            execution("next", 5, 1000, ts=DAY.isoformat()),
            execution("future", 5, 1000, ts=NOW + timedelta(minutes=1)),
        ])
        result = await ref.calculate_daily(db, NOW)
        assert not await ref.read_daily(db, NOW)
        quote = result["prices"]["energy"]
        assert quote["units"] == 9 and quote["trades"] == 3
        assert quote["price_city"] == quote["median_city"] == 3.08
        assert not quote["estimated"] and not quote["capped"]
        assert quote["volume_day"]["base"] == 0
        assert result["prices"]["biomass"]["estimated"]
        assert result["prices"]["biomass"]["price_city"] == RESOURCE_TYPES["biomass"]["base_price"]
    asyncio.run(go())


def test_reject_invalid_or_linked_deals_and_redact_ids():
    from core import market_price_reference as ref

    async def go():
        db = AsyncMongoMockClient().simulation
        good = [execution("g1", 3.06, 3), execution("g2", 3.04, 2)]
        invalid = [
            {"source": "city_sell"}, {"source": "city_buy"}, {"source": "tender"}, {"source": "supply"},
            {"buyer_id": "CITY_MARKET"}, {"seller_id": "system"}, {"buyer_id": None},
            {"buyer_id": "a", "seller_id": " A "}, {"linked": True}, {"linked": None},
            {"buyer_group": "same", "seller_group": "same"}, {"status": "cancelled"},
            {"reversed": True}, {"refunded": True}, {"tutorial": True}, {"is_city_market": True},
            {"price_city": 0.001, "total_city": 0.1}, {"price_city": 99, "total_city": 9900},
            {"price_city": 3.05}, {"total_city": float("nan")}, {"total_city": float("inf")},
            {"units": -1}, {"units": 0.5, "total_city": 2.5}, {"units": True}, {"resource": "not_a_good"},
        ]
        rows = [dict(execution(f"bad-{idx}", 5, 100), **fields) for idx, fields in enumerate(invalid)]
        rows.extend([execution("bf-backfill", 4, 100), good[0].copy()])
        await db.market_trades.insert_many(good + rows)
        report = await ref.publish_daily(db, NOW)
        q = report["prices"]["energy"]
        assert q["trades"] == 2 and q["units"] == 5 and q["price_city"] == 3.06
        assert "buyer-g1" not in str(report) and "seller-g2" not in str(report)
        assert not await db.market_prices.find_one({})
    asyncio.run(go())


def test_publish_is_idempotent_and_daily_guard_survives_restarts():
    from core import market_price_reference as ref

    async def go():
        db = AsyncMongoMockClient().simulation
        await db.market_trades.insert_many([execution("a", 5.9), execution("b", 5.9)])
        results = await asyncio.gather(*(ref.publish_daily(db, NOW) for _ in range(20)))
        assert all(r == results[0] for r in results)
        assert await db.market_price_daily.count_documents({}) == 1
        initial = results[0]["prices"]["energy"]
        assert initial["capped"] and initial["price_city"] == 3.15
        await db.market_trades.insert_one(execution("c", 2, 100))
        assert await ref.publish_daily(db, NOW) == results[0]
        tomorrow = NOW + timedelta(days=1)
        assert await ref.read_daily(db, tomorrow) is None
        new = (await ref.publish_daily(db, tomorrow))["prices"]["energy"]
        assert new["capped"] and new["price_city"] == 2.9925
        assert await db.market_price_daily.count_documents({}) == 2
    asyncio.run(go())


def test_low_liquidity_and_policy_boundaries():
    from core import market_price_reference as ref

    async def go():
        db = AsyncMongoMockClient().simulation
        await db.admin_settings.insert_one({"type": "market_price_reference", "window_days": 14,
                                             "daily_limit_pct": -1, "min_units": 0, "min_parties": True})
        await db.market_prices.insert_one({"type": "current", "prices": {"energy": 3.2, "scrap": float("inf")}})
        await db.market_trades.insert_many([
            execution("only1", 4, 200, buyer_id="single"),
            execution("only2", 4, 200, buyer_id="single", ts=(NOW - timedelta(days=12)).isoformat()),
            execution("small1", 3, 1, resource="scrap"), execution("small2", 3, 2, resource="scrap"),
        ])
        result = await ref.calculate_daily(db, NOW)
        assert result["policy"] == {"window_days": 14, "daily_limit_pct": 5, "min_units": 5, "min_parties": 2}
        q = result["prices"]["energy"]
        assert q["units"] == 400 and q["estimated"] and q["price_city"] == 3.2
        q = result["prices"]["scrap"]
        assert q["units"] == 3 and q["estimated"] and q["price_city"] == RESOURCE_TYPES["scrap"]["base_price"]
    asyncio.run(go())
