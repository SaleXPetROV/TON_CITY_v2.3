"""Free-lease reports (lease_report.py) — owner's rules of 20 Dec 2026:
the end-of-lease report and the 22:00 МСК cards on lease days 1-2 show the player's real numbers and say the same
money would have been REAL with a level-1 business.

    cd backend && python -m pytest tests/test_lease_report.py -q
"""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
import business_config as bc  # noqa: E402
import lease_report as lr  # noqa: E402

UTC = timezone.utc
START = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)          # 12:00 МСК


def run(c):
    return asyncio.run(c)


def _biz(**extra):
    return {"id": "z0", "owner": "u", "business_type": "helios", "level": 0, "is_zero_business": True,
            "icon": "☀️", "built_at": START.isoformat(), "expires_at": (START + timedelta(days=3)).isoformat(),
            "zero_map_price": 6.5, **extra}


async def _world():
    db = mongomock_motor.AsyncMongoMockClient()["lr"]
    await db.users.insert_one({"id": "u", "language": "ru", "resources": {}})
    t = lambda h: (START + timedelta(hours=h)).isoformat()   # noqa: E731
    await db.market_trades.insert_many([
        {"seller_id": "u", "buyer_id": "a", "resource": "energy", "units": 50, "total_city": 150, "ts": t(5)},
        {"seller_id": "u", "buyer_id": "b", "resource": "energy", "units": 40, "total_city": 120, "ts": t(20)},
        {"seller_id": "u", "buyer_id": "a", "resource": "energy", "units": 29, "total_city": 90, "ts": t(40)},
        {"seller_id": "u", "buyer_id": "c", "resource": "energy", "units": 99, "total_city": 300, "ts": (START - timedelta(hours=1)).isoformat()},
        {"seller_id": "u", "buyer_id": "d", "resource": "biomass", "units": 26, "total_city": 70, "ts": t(2)},  # the kit
        {"seller_id": "x", "buyer_id": "u", "resource": "scrap", "units": 5, "total_city": 15, "ts": t(31)},     # not an input
        {"seller_id": "x", "buyer_id": "u", "resource": "biomass", "units": 10, "total_city": 20, "ts": t(30)},   # the player's own purchase
    ])
    return db


def test_collect_uses_the_players_own_numbers():
    async def go():
        db = await _world()
        biz = _biz(shifts_started=7, produced_total={"energy": 128.0}, lease_income_total=0.21)
        d = await lr.collect(db, biz, {"id": "u"}, START + timedelta(days=3))
        assert (d["shifts"], d["shifts_max"]) == (7, 9)               # 72 h / 8 h shifts
        assert d["produced"] == 128 and d["sold"] == 119 and d["buyers"] == 2      # a trade before the lease is out
        assert d["sell_pct"] == 93
        assert d["income_city"] == 210 and d["spent_city"] == 20 and d["net_city"] == 190
        assert d["per_shift"] == round(bc.get_production("helios", 1) * 8 / 24, 2)
        assert d["price_city"] == 6500
    run(go())


def test_final_report_counts_the_bonus_as_real_for_the_owner():
    async def go():
        db = await _world()
        biz = _biz(shifts_started=7, produced_total={"energy": 128.0}, lease_income_total=0.21)
        d = await lr.collect(db, biz, {"id": "u"}, START + timedelta(days=3))
        doc = lr.final_doc(biz, d, "ru", taken_ton=0.19)
        assert doc["kind"] == "zero_lease_report" and doc["phase"] == "final"
        assert doc["title"].startswith("🏆 Ваша первая предпринимательская деятельность завершена")
        achievements, compare = [b["table"] for b in doc["blocks"] if "table" in b]
        assert ["Запущено смен", "7 из 9"] in achievements["rows"]
        assert ["Реализовано продукции", "93%"] in achievements["rows"]
        assert ["Заработано бонусных средств после расходов", "190 $CITY"] in achievements["rows"]
        assert compare["head"] == ["Показатель", "Аренда L0", "Владение L1"]
        assert ["Реальный баланс", "0", "190"] in compare["rows"]
        assert ["Бонусный баланс", "190", "0"] in compare["rows"]
        assert {"big": "190 реальных $CITY"} in doc["blocks"]
        assert any("190 $CITY" in (b.get("note") or "") for b in doc["blocks"])          # the bonus taken back
        assert doc["actions"][0]["label"] == "Приобрести Солнечная станция — 6 500 $CITY"
        assert [a["path"] for a in doc["actions"]] == ["/ton-island?sale=1", "/ton-island?sale=1", "/ton-island"]
        text = lr.plain_text(doc, html=True)
        assert "<b>7 из 9</b>" in text and "Приобретая бизнес" in text
        for lang in lr.LANGS:                                          # every language has every text
            assert lr.final_doc(biz, d, lang)["blocks"] and lr.evening_doc(biz, d, lang)["blocks"]
    run(go())


def test_evening_card_shows_the_lease_against_ownership():
    async def go():
        db = await _world()
        biz = _biz(shifts_started=3, produced_total={"energy": 60.0}, lease_income_total=0.245)
        now = START + timedelta(hours=10)                               # 22:00 МСК on day 1
        d = await lr.collect(db, biz, {"id": "u"}, now)
        doc = lr.evening_doc(biz, d, "ru")
        assert doc["title"] == "📊 Сравнение доходов во время аренды"
        assert doc["blocks"][0]["h"] == "☀️ Солнечная станция — Энергия"
        assert {"kv": ["Статус:", "Аренда · Уровень 0"]} in doc["blocks"]
        rows = next(b["table"]["rows"] for b in doc["blocks"] if "table" in b)
        assert ["Получение реальных средств", "❌", "✅"] in rows and ["Срок владения", "72 ч", "Бессрочно"] in rows
        quote = next(b["quote"] for b in doc["blocks"] if "quote" in b)
        assert "245 бонусных $CITY" in quote and "245 $CITY — на реальном балансе" in quote
        assert doc["actions"] == [{"label": "Прокачать на ур. 1 за 6 500 $CITY",
                                   "path": "/my-businesses?upgrade=1", "start": "go-upgrade", "intent": "primary"}]
        assert lr.plain_text(doc, html=True) == (                        # the owner's text, 23 Dec 2026
            "<b>☀️ Солнечная станция — Энергия</b>\n\n"
            "<b>Статус:</b> Аренда · Уровень 0\n"
            f"<b>Осталось времени:</b> {doc['blocks'][2]['kv'][1]}\n"
            f"• <b>Производительность:</b> {lr._num(d['per_day'])} ед./сутки\n"
            f"• Выпуск продукции за смену:\n   - L0 — Аренда {lr._num(d['per_shift'])}\n   - L1 — Владение {lr._num(d['per_shift'])}\n"
            "• Получение реальных средств: L0 — Аренда ❌ · L1 — Владение ✅\n"
            "• Возможность прокачки: L0 — Аренда ❌ · L1 — Владение ✅\n"
            "• Возможность перепродажи бизнеса: L0 — Аренда ❌ · L1 — Владение ✅\n"
            "• Срок владения:\n   - L0 — Аренда 72 ч\n   - L1 — Владение Бессрочно\n\n"
            "💰 За время аренды вы заработали 245 бонусных $CITY.\n"
            "При владении бизнесом первого уровня ваш результат за этот период составил бы 245 $CITY — на реальном балансе.")
        for lang in lr.LANGS:
            text = lr.plain_text(lr.evening_doc(biz, d, lang), html=True)
            assert text.count("<b>") == 4 and "{" not in text and "100%" not in text, (lang, text)
    run(go())


@pytest.mark.parametrize("hours_after_start,expected", [
    (10, "2026-12-20"),      # 22:00 МСК, day 1
    (9, None),               # 21:00 МСК — not the hour
    (34, "2026-12-21"),      # 22:00 МСК, day 2
    (72 + 10, None),         # the lease is over
])
def test_evening_day(hours_after_start, expected):
    assert lr.evening_day(_biz(), START + timedelta(hours=hours_after_start)) == expected


def test_evening_cards_wait_six_hours_and_stop_after_two():
    late = _biz(built_at=(START + timedelta(hours=8, minutes=30)).isoformat())    # taken at 20:30 МСК
    assert lr.evening_day(late, START + timedelta(hours=10)) is None
    assert lr.evening_day(_biz(lease_evening_days=["2026-12-20"]), START + timedelta(hours=10, minutes=20)) is None
    assert lr.evening_day(_biz(lease_evening_days=["a", "b"]), START + timedelta(hours=34)) is None


def test_send_evening_once_per_day_even_with_two_workers(monkeypatch):
    sent = AsyncMock()
    monkeypatch.setattr("core.notify.notify_user", sent)

    async def go():
        db = await _world()
        await db.businesses.insert_one(_biz(lease_income_total=0.1))
        biz = await db.businesses.find_one({"id": "z0"}, {"_id": 0})
        user = await db.users.find_one({"id": "u"})
        now = START + timedelta(hours=10, minutes=5)
        res = await asyncio.gather(lr.send_evening(db, biz, user, now), lr.send_evening(db, biz, user, now))
        assert sorted(res) == [False, True] and sent.await_count == 1
        kw = sent.await_args.kwargs
        assert kw["type_key"] == "zero_lease_report" and kw["payload"]["phase"] == "evening"
        assert kw["pretranslated"] is True and "<b>" in kw["telegram_message"]
        assert (await db.businesses.find_one({"id": "z0"}))["lease_evening_days"] == ["2026-12-20"]
    run(go())


def test_lease_job_sends_the_evening_card(monkeypatch):
    import zero_lease
    sent = AsyncMock()
    monkeypatch.setattr("core.notify.notify_user", sent)
    now = datetime.now(UTC)
    msk_22 = now.astimezone(lr.MSK).replace(hour=22, minute=5, second=0, microsecond=0)
    fake_now = msk_22.astimezone(UTC)
    monkeypatch.setattr(zero_lease, "_now", lambda: fake_now)

    async def go():
        db = await _world()
        await db.businesses.insert_one(_biz(built_at=(fake_now - timedelta(hours=12)).isoformat(),
                                            expires_at=(fake_now + timedelta(hours=60)).isoformat()))
        await zero_lease.process_zero_lease(db)
        await zero_lease.process_zero_lease(db)                         # the next sweep 10 min later: no repeat
        phases = [c.kwargs["payload"].get("phase") for c in sent.await_args_list if c.kwargs.get("payload")]
        assert phases.count("evening") == 1
    run(go())


def test_old_practice_kits_move_to_the_warehouse_once():
    import zero_lease

    async def go():
        db = await _world()
        await db.businesses.insert_one(_biz(zero_trial={"initial_inputs": {"biomass": 26},
                                                        "remaining_inputs": {"biomass": 20.5},
                                                        "practice_output": {"energy": 3}}))
        assert await zero_lease.migrate_practice_kits(db) == 1
        assert await zero_lease.migrate_practice_kits(db) == 0
        assert (await db.users.find_one({"id": "u"}))["resources"]["biomass"] == 20.5
        z = (await db.businesses.find_one({"id": "z0"}))["zero_trial"]
        assert "remaining_inputs" not in z and "practice_output" not in z
    run(go())


def test_a_lease_lost_another_way_gets_the_final_report(monkeypatch):
    import zero_lease
    sent = AsyncMock()
    monkeypatch.setattr("core.notify.notify_user", sent)
    monkeypatch.setattr(zero_lease, "take_lease_bonus", AsyncMock(return_value=0.0))

    async def go():
        db = await _world()
        biz = _biz(shifts_started=2, produced_total={"energy": 30.0})
        user = await db.users.find_one({"id": "u"})
        await zero_lease.lease_lost(db, biz, "u", user)
        payload = sent.await_args.kwargs["payload"]
        assert payload["kind"] == "zero_lease_report" and payload["phase"] == "final"
    run(go())


def _expire_world(extra_business=False):
    async def make():
        db = await _world()
        await db.users.update_one({"id": "u"}, {"$set": {
            "balance_ton": 1.0, "bonus_balance": 0.5,
            "resources": {"energy": 40.0, "biomass": 12.0, "neuro_core_tutorial": 1}}})
        await db.businesses.insert_one(_biz(expires_at=(datetime.now(UTC) - timedelta(minutes=1)).isoformat()))
        if extra_business:
            await db.businesses.insert_one({"id": "own", "owner": "u", "business_type": "helios", "level": 1})
        await db.market_listings.insert_many([
            {"id": "l1", "seller_id": "u", "resource_type": "energy", "amount": 30, "status": "active"},
            {"id": "l2", "seller_id": "other", "resource_type": "energy", "amount": 5, "status": "active"}])
        await db.market_orders.insert_one({"id": "o1", "user_id": "u", "side": "buy", "status": "active",
                                           "resource_id": "biomass", "escrow_ton": 0.3, "escrow_bonus_ton": 0.1})
        await db.supply_contracts.insert_one({"id": "sc", "seller_id": "u", "status": "open"})
        return db
    return make


def test_lease_end_takes_the_players_lots_orders_and_stock(monkeypatch):
    import spot_market
    import zero_lease
    sent = AsyncMock()
    monkeypatch.setattr("core.notify.notify_user", sent)

    async def go():
        db = await _expire_world()()
        spot_market.init(db)
        biz = await db.businesses.find_one({"id": "z0"}, {"_id": 0})
        assert await zero_lease._expire_zero_business(db, biz) is True
        assert (await db.market_listings.find_one({"id": "l1"}))["status"] == "cancelled"      # goods not returned
        assert (await db.market_listings.find_one({"id": "l2"}))["status"] == "active"         # someone else's lot
        assert (await db.market_orders.find_one({"id": "o1"}))["status"] == "cancelled"
        assert (await db.supply_contracts.find_one({"id": "sc"}))["status"] == "cancelled"
        u = await db.users.find_one({"id": "u"})
        assert u["resources"] == {"neuro_core_tutorial": 1}                                     # gift boosters stay
        assert u["balance_ton"] == pytest.approx(1.2) and u["bonus_balance"] == pytest.approx(0.6)  # order money back
        assert await db.transactions.count_documents({"type": "zero_lease_stock_removed"}) == 1
        report = sent.await_args.kwargs["payload"]
        assert {"note": lr.tr("cleared", "ru")} in report["blocks"]
    run(go())


def test_lease_end_keeps_the_stock_of_a_player_with_another_business(monkeypatch):
    import spot_market
    import zero_lease
    monkeypatch.setattr("core.notify.notify_user", AsyncMock())

    async def go():
        db = await _expire_world(extra_business=True)()
        spot_market.init(db)
        biz = await db.businesses.find_one({"id": "z0"}, {"_id": 0})
        assert await zero_lease._expire_zero_business(db, biz) is True
        assert (await db.users.find_one({"id": "u"}))["resources"]["energy"] == 40
        assert (await db.market_listings.find_one({"id": "l1"}))["status"] == "active"
    run(go())


def test_bonus_parked_in_a_buy_order_is_still_taken_back(monkeypatch):
    """Security review: the lease bonus can't hide from the clawback in a bid that never fills — bonus buy orders
    are closed (money back to the balances) before the bonus earned on the lease is taken."""
    import spot_market
    import zero_lease
    monkeypatch.setattr("core.notify.notify_user", AsyncMock())

    async def go():
        db = await _expire_world(extra_business=True)()        # even with another business the bonus goes back
        spot_market.init(db)
        await db.businesses.update_one({"id": "z0"}, {"$set": {"lease_bonus_earned": 0.6}})
        biz = await db.businesses.find_one({"id": "z0"}, {"_id": 0})
        assert await zero_lease._expire_zero_business(db, biz) is True
        u = await db.users.find_one({"id": "u"})
        assert (await db.market_orders.find_one({"id": "o1"}))["status"] == "cancelled"
        assert u["bonus_balance"] == pytest.approx(0.0)        # 0.5 on the balance + 0.1 from the order, all taken
        assert u["balance_ton"] == pytest.approx(1.2)          # the order's real part is the player's own
    run(go())
