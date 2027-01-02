"""Приёмка по ТЗ, группа C (C1–C11, критичные).

Все денежные/ресурсные сценарии идут на одноразовой базе локального replica set (tzkit.rs):
настоящие транзакции, уникальные ключи и гонки asyncio.gather (20/50/100 запросов, как в 8.2).
Внешние сервисы (Telegram, уведомления, квесты) подменяются.
"""
import asyncio
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import jwt
from core.db_indexes import ensure_tick
import pytest
from fastapi import FastAPI, HTTPException

from tzkit import rs, assert_no_negatives
import business_config as bc  # noqa: E402

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
NOW = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)
EPS = 2e-6


# ───────────────────────────── общие помощники ─────────────────────────────

async def snapshot(db):
    out = {}
    for name in sorted(await db.list_collection_names()):
        if name.startswith("system."):
            continue
        out[name] = await db[name].find({}).sort("_id", 1).to_list(None)
    return out


async def total(coll, field, query=None):
    return sum(float(d.get(field) or 0) for d in await coll.find(query or {}).to_list(None))


def assert_split(paid_real, paid_bonus, got_real, got_bonus, eps=EPS):
    """C9/2.1: продавец получает real только из real-части и в той же пропорции."""
    assert got_real <= paid_real + eps, f"real продавца {got_real} > real покупателя {paid_real}"
    assert got_bonus <= paid_bonus + eps, f"bonus продавца {got_bonus} > bonus покупателя {paid_bonus}"
    paid, got = paid_real + paid_bonus, got_real + got_bonus
    assert paid > 0 and got > 0
    assert abs(got_real / got - paid_real / paid) <= 1e-4, (paid_real, paid_bonus, got_real, got_bonus)


def lot(key="L", seller="s", amount=10, price=0.003, resource="energy", business="biz-s"):
    return {"id": key, "status": "active", "resource_type": resource, "seller_id": seller,
            "business_id": business, "price_per_unit": price, "amount": amount,
            "created_at": "2026-12-17T00:00:00+00:00"}


async def market_env(db, monkeypatch, buyers=None, *, seller_level=1):
    """Сервер на тестовой базе; продавец `s` (бизнес L1) и покупатели {id: (real, bonus)}."""
    from server_parts import server
    import core.sale_notify
    await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    monkeypatch.setattr(server, "_get_buyer_free_warehouse", AsyncMock(return_value=100_000))
    await db.users.insert_one({"id": "s", "username": "s", "balance_ton": 0.0, "bonus_balance": 0.0,
                               "resources": {}})
    biz = {"id": "biz-s", "owner": "s", "level": seller_level, "business_type": "helios"}
    if seller_level == 0:
        biz.update(is_zero_business=True)
    await db.businesses.insert_one(biz)
    for uid, (real, bonus) in (buyers or {}).items():
        await db.users.insert_one({"id": uid, "username": uid, "balance_ton": real, "bonus_balance": bonus,
                                   "resources": {}})
        await db.businesses.insert_one({"id": "biz-" + uid, "owner": uid, "level": 1, "business_type": "helios"})
    return server


def user(uid, **kw):
    return SimpleNamespace(id=uid, username=uid, wallet_address=kw.get("wallet"), email=None)


async def seller_delta(db, uid="s", base=(0.0, 0.0)):
    u = await db.users.find_one({"id": uid})
    return (u.get("balance_ton") or 0) - base[0], (u.get("bonus_balance") or 0) - base[1]


# ═════════════════════════════ C1 / C2 / C6 — старые эмиттеры ═════════════════════════════

def _legacy_app(server, db):
    from core import dependencies
    from routes.business_mgmt import create_business_mgmt_router
    app = FastAPI()
    app.include_router(server.api_router)
    app.include_router(create_business_mgmt_router(db))

    async def player():
        return SimpleNamespace(id="player", wallet_address="wallet", email=None, username="player")
    for dep in (server.get_current_user, dependencies.get_current_user):
        app.dependency_overrides[dep] = player
    return app


async def _seed_player(db):
    await db.users.insert_one({"id": "player", "wallet_address": "wallet", "balance_ton": 6.5, "bonus_balance": 8.0,
                               "xp": 40, "level": 2, "resources": {"energy": 20, "biomass": 30},
                               "plots_owned": ["plot"], "businesses_owned": ["a"]})
    await db.plots.insert_one({"id": "plot", "owner": "player"})
    await db.businesses.insert_one({"id": "a", "owner": "player", "plot_id": "plot", "level": 1, "xp": 5,
                                    "business_type": "helios", "durability": 100,
                                    "last_collection": "2025-01-01T00:00:00+00:00",
                                    "last_tick": "2025-01-01T00:00:00+00:00",
                                    "storage": {"capacity": 1000, "items": {"energy": 3}}})
    await db.platform_ledger.insert_one({"id": "baseline", "ton": 6.5})
    await db.wallet_ledger.insert_one({"_id": "existing", "amount_micro": 6_500_000})
    await db.transactions.insert_one({"id": "tx0", "user_id": "player", "amount_ton": 1})


async def _hammer(app, method, path, n):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        return await asyncio.gather(*(api.request(method, path) for _ in range(n)))


@pytest.mark.tz("C1")
def test_c1_legacy_income_urls_410_and_change_nothing_under_100_parallel(monkeypatch):
    async def run(db):
        from server_parts import server
        monkeypatch.setattr(server, "db", db)
        await _seed_player(db)
        before = await snapshot(db)
        app = _legacy_app(server, db)
        for method, path in (("POST", "/api/my/collect-all"), ("POST", "/api/income/collect-all"),
                             ("POST", "/api/business/a/collect"), ("GET", "/api/income/pending")):
            answers = await _hammer(app, method, path, 100)
            assert {r.status_code for r in answers} == {410}, path
        assert await snapshot(db) == before          # real, bonus, ресурсы, ledger, транзакции
    rs(run)


@pytest.mark.tz("C1")
def test_c1_no_income_collector_and_no_client_links():
    code = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                     for p in BACKEND.rglob("*.py") if "tests" not in p.parts and "node_modules" not in p.parts)
    assert "class IncomeCollector" not in code
    assert "def calculate_pending_income" not in code
    client = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                       for p in (REPO / "frontend" / "src").rglob("*") if p.suffix in (".js", ".jsx", ".ts", ".tsx"))
    for pattern in (r"collect-all", r"income/collect", r"income/pending", r"businesses/collect",
                    r"/business/\$\{[^}]+\}/collect", r"economy/trade"):
        assert not re.search(pattern, client), pattern
    from server_parts import server
    paths = server.app.openapi()["paths"]
    # /api/demo/* — песочница (demo_profiles), не трогает реальные балансы
    assert not any(("collect-all" in p or "income/" in p or p.endswith("/collect") and "business" in p)
                   and not p.startswith("/api/demo/") for p in paths)


@pytest.mark.tz("C2")
def test_c2_legacy_resource_collect_410_then_tick_gives_exactly_one_interval(monkeypatch):
    import background_tasks as bt
    from core import production_batch as batch

    async def run(db):
        from server_parts import server
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(bt, "TELEGRAM_ENABLED", False)
        monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
        monkeypatch.setattr(batch.smart_notify, "send_bg", lambda *a, **k: None)
        await ensure_tick(db)
        await db.users.insert_one({"id": "player", "wallet_address": "wallet", "xp": 40, "level": 2,
                                   "balance_ton": 1.0, "bonus_balance": 0.0, "resources": {"biomass": 30}})
        await db.businesses.insert_one(_biz("a", owner="player", xp=5))
        before = await snapshot(db)
        answers = await _hammer(_legacy_app(server, db), "POST", "/api/businesses/collect/a", 100)
        assert {r.status_code for r in answers} == {410}
        assert await snapshot(db) == before            # до тика склад и XP неизменны
        u0 = await db.users.find_one({"id": "player"})
        await bt.economic_tick(now=NOW)
        u1 = await db.users.find_one({"id": "player"})
        # helios L1: 110 energy/сутки, ровно одна минута → 110/1440 (в микроединицах)
        assert u1["resources"]["energy"] == pytest.approx(110 / 1440, abs=1e-6)
        assert u1.get("xp") == u0.get("xp") and u1.get("level") == u0.get("level")
        assert (await bt.economic_tick(now=NOW + timedelta(seconds=30)))["status"] == "already_completed"
        assert (await db.users.find_one({"id": "player"}))["resources"] == u1["resources"]
        assert await db.resource_transactions.count_documents({}) == 1
    rs(run)


@pytest.mark.tz("C6")
def test_c6_economy_trade_410_and_no_effect_under_100_parallel(monkeypatch):
    async def run(db):
        from server_parts import server
        monkeypatch.setattr(server, "db", db)
        await _seed_player(db)
        await db.market_listings.insert_one(lot(seller="other"))
        before = await snapshot(db)
        answers = await _hammer(_legacy_app(server, db), "POST", "/api/economy/trade", 100)
        assert {r.status_code for r in answers} == {410}
        assert await snapshot(db) == before
    rs(run)


@pytest.mark.tz("C6", "C9")
def test_c6_order_cannot_oversell_and_short_buyer_changes_nothing(monkeypatch):
    """Замена /economy/trade — общий /market/buy: 20 покупателей по 1 ед. на лот из 10."""
    async def run(db):
        buyers = {f"b{i:02d}": (1.0, 0.0) for i in range(20)}
        buyers["poor"] = (0.001, 0.0)
        s = await market_env(db, monkeypatch, buyers)
        await db.market_listings.insert_one(lot(amount=10))
        before_poor = await snapshot(db)
        with pytest.raises(HTTPException):
            await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="p"), user("poor"))
        assert await snapshot(db) == before_poor       # ордер не тронут, продавцу ничего
        results = await asyncio.gather(*(s.buy_from_market(
            s.BuyFromMarketRequest(listing_id="L", amount=1, request_id="r-" + b), user(b))
            for b in buyers if b != "poor"), return_exceptions=True)
        ok = [r for r in results if isinstance(r, dict)]
        assert len(ok) == 10, [type(r).__name__ for r in results]
        assert all(isinstance(r, HTTPException) for r in results if not isinstance(r, dict))
        listing = await db.market_listings.find_one({"id": "L"})
        assert listing["amount"] == 0 and listing["status"] == "sold"
        assert await db.transactions.count_documents({"tx_type": "market_purchase"}) == 10
        got = [(await db.users.find_one({"id": b})).get("resources", {}).get("energy", 0) for b in buyers]
        assert sum(got) == 10
        await assert_no_negatives(db)
    rs(run)


# ═════════════════════════════ C3 — дробное производство ═════════════════════════════

def _biz(bid, owner="u", **overrides):
    return {"id": bid, "business_type": "helios", "level": 1, "owner": owner, "durability": 100,
            "last_tick": (NOW - MINUTE).isoformat(), "last_wear_update": (NOW - MINUTE).isoformat(),
            "shift_started_at": (NOW - MINUTE).isoformat(),
            "shift_ends_at": (NOW + timedelta(hours=5)).isoformat(), **overrides}


async def _tick_env(db, monkeypatch):
    import background_tasks as bt
    from core import production_batch as batch
    monkeypatch.setattr(bt, "TELEGRAM_ENABLED", False)
    monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
    monkeypatch.setattr(batch.smart_notify, "send_bg", lambda *a, **k: None)
    await ensure_tick(db)
    return bt


@pytest.mark.tz("C3")
@pytest.mark.parametrize("btype", ["validator", "gram_bank", "dex", "casino", "arena", "incubator", "bridge"])
@pytest.mark.parametrize("level", [1, 2, 3])
def test_c3_1440_minutes_match_daily_table_for_every_t3_low_level(btype, level):
    from bson import BSON
    from core import production as p
    cfg = p.configuration({}, False)
    b = {"business_type": btype, "level": level}
    recipe = p.recipe_for(b, cfg)
    stock = {k: float(v) for k, v in recipe["inputs"].items()}
    for minute in range(1440):
        c = p.plan_cycle(b, stock, recipe, p.MINUTE_US, p.ONE, p.ONE, 10**9)
        p.apply_cycle(stock, recipe["produces"], c)
        b.update(production_carry=c.carry, consumption_carry=c.input_carry)
        if minute in (1, 700):                      # «рестарт»: состояние только из BSON
            b, stock = [BSON(BSON.encode(d)).decode() for d in (b, stock)]
    assert stock[recipe["produces"]] == pytest.approx(recipe["output"], abs=1e-6)
    assert all(abs(stock[k]) <= 1e-6 for k in recipe["inputs"])


@pytest.mark.tz("C3")
def test_c3_real_tick_carry_persists_between_runs_and_zero_output_consumes_nothing(monkeypatch):
    async def run(db):
        bt = await _tick_env(db, monkeypatch)
        await db.users.insert_one({"id": "u", "resources": {"energy": 259, "neurocode": 36}})
        await db.businesses.insert_one(_biz("v", business_type="validator",
                                            shift_ends_at=(NOW + timedelta(hours=2)).isoformat()))
        # заполненный склад: выпуск 0 → входы не списываются
        await db.users.insert_one({"id": "full", "resources": {"energy": 259, "neurocode": 36}})
        await db.businesses.insert_one(_biz("f", owner="full", business_type="validator",
                                            storage={"capacity": 1}))
        full_before = (await db.users.find_one({"id": "full"}))["resources"]
        for i in range(60):
            await bt.economic_tick(now=NOW + i * MINUTE)
        u = await db.users.find_one({"id": "u"})
        biz = await db.businesses.find_one({"id": "v"})
        produced = u["resources"].get("neuro_core", 0)
        carry = biz["production_carry"]["neuro_core"]
        # 60 минут validator L1 = 3/24 = 0.125 ед.: склад + carry без потерь
        from core import production as p
        assert produced * p.MICRO * p.DAY_US + carry == pytest.approx(3 * p.MICRO * 60 * p.MINUTE_US, rel=1e-9)
        assert produced == pytest.approx(0.125, abs=1e-6)
        assert (await db.users.find_one({"id": "full"}))["resources"] == full_before
        assert await db.production_runs.count_documents({"status": "completed"}) == 60
    rs(run)


@pytest.mark.tz("C3")
def test_c3_twenty_businesses_compete_for_one_stock_and_period_counted_once(monkeypatch):
    async def run(db):
        bt = await _tick_env(db, monkeypatch)
        await db.users.insert_one({"id": "u", "resources": {"biomass": 0.02}})
        await db.businesses.insert_many([_biz(f"b{i:02d}") for i in range(20)])
        res = await asyncio.gather(*(bt.economic_tick(now=NOW) for _ in range(20)))
        assert sum(r.get("status") == "completed" for r in res) == 1
        u = await db.users.find_one({"id": "u"})
        assert u["resources"]["biomass"] >= 0
        moves = await db.resource_transactions.find({}).to_list(None)
        used = sum(m.get("inputs_micro", {}).get("biomass", 0) for m in moves)
        assert used <= 20_000                         # не больше, чем было на складе
        await bt.economic_tick(now=NOW + timedelta(seconds=10))
        assert await db.resource_transactions.count_documents({}) == len(moves)
        await assert_no_negatives(db)
    rs(run)


# ═════════════════════════════ C4 — туториал ═════════════════════════════

SECRET = "tz-test-key-not-for-real-sessions-0000000"
OWN = {"biomass": 17, "neuro_core": 10, "energy": 91}


async def _tutorial_app(db, monkeypatch, uid="newbie"):
    import quests
    from routes.tutorial import create_tutorial_router
    from tutorial_guard import TutorialGuardMiddleware
    monkeypatch.setenv("TUTORIAL_ENABLED", "1")
    monkeypatch.setenv("ONBOARDING_MODE", "tutorial")
    monkeypatch.setattr(quests, "_DB", db)
    await db.users.insert_one({"id": uid, "resources": dict(OWN), "balance_ton": 3.5, "bonus_balance": 1.0})
    app = FastAPI()
    app.include_router(create_tutorial_router(db, SECRET))
    app.add_middleware(TutorialGuardMiddleware, db=db, secret_key=SECRET)

    @app.api_route("/api/{action:path}", methods=["POST", "PUT", "DELETE", "PATCH", "GET"])
    async def sample(action: str):
        return {"action": action}
    token = jwt.encode({"sub": uid}, SECRET, algorithm="HS256")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                             headers={"Authorization": f"Bearer {token}"})


async def _drive(api, until):
    for _ in range(20):
        st = (await api.get("/api/tutorial/status")).json()
        step = st["current_step_id"]
        if step == until or not st["active"]:
            return st
        if step == "fake_buy_plot":
            p = st["state"]["tutorial_plot"]
            r = await api.post("/api/tutorial/fake-buy-plot", json={"x": p["x"], "y": p["y"]})
        elif step == "buy_lot":
            r = await api.post("/api/tutorial/buy-lot", json={"amount": 5})
        elif step == "create_lot":
            r = await api.post("/api/tutorial/create-lot", json={"amount": 4, "price_per_unit": 0.1})
        else:
            r = await api.post("/api/tutorial/advance", json={"step_id": step})
        assert r.status_code == 200, (step, r.text)
    raise AssertionError("tutorial step not reached")


@pytest.mark.tz("C4")
def test_c4_twenty_parallel_start_and_reset_one_session_one_grant(monkeypatch):
    async def run(db):
        async with await _tutorial_app(db, monkeypatch) as api:
            calls = [api.post("/api/tutorial/start") for _ in range(20)]
            calls += [api.post("/api/tutorial/reset") for _ in range(20)]
            res = await asyncio.gather(*calls)
            assert all(r.status_code == 200 for r in res)
            sessions = {r.json().get("session_id") for r in res[:20]} - {None}
            assert len(sessions) <= 1
            u = await db.users.find_one({"id": "newbie"})
            assert u["resources"] == OWN
            # после завершения/сброса повторный старт не открывает новую сессию и не даёт награду
            if u.get("tutorial_status") == "in_progress":
                await api.post("/api/tutorial/reset")
            again = await asyncio.gather(*(api.post("/api/tutorial/start") for _ in range(20)))
            assert all(not r.json().get("active") for r in again)
            u2 = await db.users.find_one({"id": "newbie"})
            assert u2.get("tutorial_session_id") == u.get("tutorial_session_id") or u.get("tutorial_status") != "completed"
            assert u2["resources"] == OWN and u2["balance_ton"] == 3.5 and u2["bonus_balance"] == 1.0
    rs(run)


@pytest.mark.tz("C4")
def test_c4_completed_tutorial_cannot_repeat_reward_once_under_20_finishes(monkeypatch):
    async def run(db):
        async with await _tutorial_app(db, monkeypatch) as api:
            assert (await api.post("/api/tutorial/start")).status_code == 200
            await _drive(api, "finish")
            res = await asyncio.gather(*(api.post("/api/tutorial/finish", json={"t3_choice": "neuro_core"})
                                         for _ in range(20)))
            assert all(r.status_code in (200, 409) for r in res)
            assert sum(r.json().get("t3_reward") == "neuro_core" for r in res if r.status_code == 200) == 1
            u = await db.users.find_one({"id": "newbie"})
            assert u["resources"].get("neuro_core_tutorial") == 1
            sid = u["tutorial_session_id"]
            st = (await api.post("/api/tutorial/start")).json()
            assert st.get("already_completed") and not st.get("active")
            await api.post("/api/tutorial/finish", json={"t3_choice": "gold_bill"})
            u2 = await db.users.find_one({"id": "newbie"})
            assert u2["tutorial_session_id"] == sid
            assert {k: v for k, v in u2["resources"].items() if not k.endswith("_tutorial")} == OWN
            assert sum(v for k, v in u2["resources"].items() if k.endswith("_tutorial")) == 1
    rs(run)


@pytest.mark.tz("C4")
def test_c4_trading_blocked_during_tutorial_and_open_after(monkeypatch):
    from tutorial_steps import is_write_blocked_during_tutorial as blocked
    for path in ("/api/market/buy", "/api/market/list", "/api/market/order", "/api/market/land/buy",
                 "/api/tenders", "/api/tenders/x/offer", "/api/business/b1/upgrade", "/api/island/buy/1/2",
                 "/api/blackout/contribute", "/api/trade/contract", "/api/economy/trade",
                 "/api/cities/c/plots/1/2/buy"):
        assert blocked("POST", path), path

    async def run(db):
        async with await _tutorial_app(db, monkeypatch) as api:
            await api.post("/api/tutorial/start")
            for path in ("/api/market/buy", "/api/market/order", "/api/tenders/t/offer",
                         "/api/business/b1/upgrade", "/api/island/buy/1/2", "/api/blackout/contribute"):
                assert (await api.post(path)).status_code == 403, path
            assert (await api.get("/api/market/listings")).status_code == 200
            await api.post("/api/tutorial/reset")
            assert (await api.post("/api/market/buy")).status_code == 200
    rs(run)


@pytest.mark.tz("C4")
def test_c4_cancel_removes_only_unspent_grant_and_keeps_own_inventory(monkeypatch):
    async def run(db):
        async with await _tutorial_app(db, monkeypatch) as api:
            await api.post("/api/tutorial/start")
            st = await _drive(api, "go_trading_my")       # выданы biomass 50 и neuro_core 5 учебных
            assert st["state"]["granted_resources"] == {"biomass": 50, "neuro_core": 5}
            assert (await db.users.find_one({"id": "newbie"}))["resources"] == OWN
            # во время обучения собственный склад меняется (продажа/производство/депозит)
            await db.users.update_one({"id": "newbie"}, {"$set": {"resources.neuro_core": 2, "resources.energy": 95},
                                                         "$inc": {"balance_ton": 1.0}})
            res = await asyncio.gather(*(api.post("/api/tutorial/reset") for _ in range(20)))
            assert all(r.status_code == 200 for r in res)
            u = await db.users.find_one({"id": "newbie"})
            assert u["resources"] == {"biomass": 17, "neuro_core": 2, "energy": 95}   # snapshot не восстановлен
            assert u["balance_ton"] == 4.5
            assert not u.get("tutorial_state") and u.get("tutorial_status") == "completed"
            assert await db.market_listings.count_documents({}) == 0
            assert await db.businesses.count_documents({}) == 0
    rs(run)


# ═════════════════════════════ C5 — промокоды ═════════════════════════════

async def _promo(db, max_uses=10, amount="0.5", code="GIFT"):
    from core import promo_codes as pc
    await db.users.insert_one({"id": "fin", "balance_ton": 100.0, "bonus_balance": 0.0})
    doc = await pc.create(db, "fin", pc.PromoCreateRequest(name="Gift", code=code, amount=Decimal(amount),
                                                          max_uses=max_uses))
    await pc.fund(db, "fin", doc["id"], int(Decimal(amount) * max_uses * 1_000_000))
    return pc, doc


@pytest.mark.tz("C5")
def test_c5_fifty_parallel_activations_of_one_user_pay_once_and_replay_same(monkeypatch):
    async def run(db):
        pc, doc = await _promo(db)
        await db.users.insert_one({"id": "p", "balance_ton": 0.0, "bonus_balance": 0.0})
        res = await asyncio.gather(*(pc.activate(db, "p", "gift") for _ in range(50)), return_exceptions=True)
        ok = [r for r in res if isinstance(r, dict)]
        assert ok and all(r == ok[0] for r in ok)
        assert all(isinstance(e, HTTPException) and e.status_code == 409 for e in res if not isinstance(e, dict))
        u = await db.users.find_one({"id": "p"})
        assert u["balance_ton"] == pytest.approx(0.5) and u.get("bonus_balance", 0) == 0
        assert await db.promo_uses.count_documents({"promo_id": doc["id"], "user_id": "p"}) == 1
        assert (await db.promos.find_one({"id": doc["id"]}))["current_uses"] == 1
        assert await pc.activate(db, "p", "GIFT") == ok[0]          # повтор → прежний результат
        assert (await db.users.find_one({"id": "p"}))["balance_ton"] == pytest.approx(0.5)
        assert await db.transactions.count_documents({"type": "promo_activation"}) == 1
        await assert_no_negatives(db)
    rs(run)


@pytest.mark.tz("C5")
def test_c5_hundred_users_max_uses_ten_and_budget_is_funded(monkeypatch):
    async def run(db):
        pc, doc = await _promo(db, max_uses=10)
        await db.users.insert_many([{"id": f"u{i:03d}", "balance_ton": 0.0} for i in range(100)])
        res = await asyncio.gather(*(pc.activate(db, f"u{i:03d}", "GIFT") for i in range(100)),
                                   return_exceptions=True)
        assert sum(isinstance(r, dict) for r in res) == 10
        paid = await db.users.count_documents({"id": {"$regex": "^u"}, "balance_ton": {"$gt": 0}})
        assert paid == 10
        promo = await db.promos.find_one({"id": doc["id"]})
        assert promo["current_uses"] == 10
        assert await db.promo_uses.count_documents({"promo_id": doc["id"]}) == 10
        fin = await db.users.find_one({"id": "fin"})
        assert fin["balance_ton"] == pytest.approx(95.0)          # выплаты только из резерва
        paid_total = await total(db.users, "balance_ton", {"id": {"$regex": "^u"}})
        assert paid_total == pytest.approx(5.0)
        await assert_no_negatives(db)
    rs(run)


@pytest.mark.tz("C5")
def test_c5_unique_promo_claim_index_created_by_migration():
    async def run(db):
        from scripts import economy_indexes
        await economy_indexes.migrate(db, apply=True)
        info = await db.promo_uses.index_information()
        assert any(v.get("unique") and [k for k, _ in v["key"]] == ["promo_id", "user_id"] for v in info.values())
    rs(run)


# ═════════════════════════════ C7 — бизнес уровня 0 ═════════════════════════════

async def _register(db):
    from zero_business import create_zero_listing

    async def register(business, u, session):
        lid, _ = await create_zero_listing(db, business, u["id"], u.get("username"), uuid, datetime, timezone,
                                           session=session)
        return lid
    return register


@pytest.mark.tz("C7")
def test_c7_t3_level0_capture_refused_and_t1_grant_once_under_20_claims():
    async def run(db):
        from core import zero_trial
        reg = await _register(db)
        await db.users.insert_one({"id": "z", "username": "z", "balance_ton": 0.0, "bonus_balance": 0.0,
                                   "resources": {"biomass": 3}})
        with pytest.raises(HTTPException):
            await zero_trial.claim(db, "z", {"x": 0, "y": 0, "zone": "outer"}, "validator", 9.0, reg)
        res = await asyncio.gather(*(zero_trial.claim(db, "z", {"x": i, "y": 1, "zone": "outer"}, "helios", 5.0, reg)
                                     for i in range(20)), return_exceptions=True)
        assert sum(isinstance(r, dict) for r in res) == 1
        u = await db.users.find_one({"id": "z"})
        assert u["bonus_balance"] == 0 and u["balance_ton"] == 0     # ни bonus, ни real
        # решение владельца 20.12.2026 (вместо учебной партии ТЗ C7): стартовый набор на сутки — на склад, один раз
        kit = bc.get_consumption_breakdown("helios", 1)
        assert u["resources"] == {"biomass": 3 + kit["biomass"]}
        assert await db.businesses.count_documents({"owner": "z"}) == 1
        biz = await db.businesses.find_one({"owner": "z"})
        assert biz["zero_trial"]["business_id"] == biz["id"] and biz["zero_trial"]["initial_inputs"] == kit
        # автолистинг на выкуп сохранён: создаётся в той же транзакции захвата, цена = карта × 1.2
        listing = await db.land_listings.find_one({"business_id": biz["id"]})
        assert listing and listing["is_zero_business"] and listing["status"] == "active"
        assert listing["price"] == pytest.approx(5.0 * 1.2)
    rs(run)


@pytest.mark.tz("C7")
def test_c7_expiry_takes_the_lease_stock_and_recapture_does_not_repeat_grant():
    async def run(db):
        from core import zero_trial
        import zero_lease
        reg = await _register(db)
        await db.users.insert_one({"id": "z", "username": "z", "balance_ton": 0.0, "bonus_balance": 0.0,
                                   "resources": {"biomass": 3, "energy": 7}})
        await zero_trial.claim(db, "z", {"x": 1, "y": 1, "zone": "outer"}, "helios", 5.0, reg)
        biz = await db.businesses.find_one({"owner": "z"})
        await db.users.update_one({"id": "z"}, {"$set": {"resources.energy": 9}})   # личный склад меняется
        assert await zero_lease._expire_zero_business(db, biz)
        u = await db.users.find_one({"id": "z"})
        assert not u.get("resources")          # решение владельца: со складом и лотами уходят с концом аренды
        assert u["bonus_balance"] == 0 and u["balance_ton"] == 0
        for xy in range(5):                                            # «пауза» и повторный захват
            with pytest.raises(HTTPException):
                await zero_trial.claim(db, "z", {"x": 5 + xy, "y": 2, "zone": "outer"}, "helios", 5.0, reg)
        assert await db.businesses.count_documents({"owner": "z"}) == 0
        assert await db.transactions.count_documents({"type": "zero_trial", "user_id": "z"}) == 1
    rs(run)


@pytest.mark.tz("C7")
def test_c7_guide_free_lots_count_only_t1_trial_plots():
    async def run(db):
        import presale_gate as pg
        from core.ttl_cache import invalidate
        invalidate("")
        cells = [{"x": i, "y": 0, "district": 1, "zone": "a", "pre_business": t}
                 for i, t in enumerate(["helios", "cold_storage", "chip_factory", "validator"])]
        await db.islands.insert_one({"id": "ton_island", "cells": cells})
        await db.admin_settings.insert_one({"type": "presale", "active": True, "map_id": "ton_island",
                                            "selected_plots": [{"x": c["x"], "y": c["y"]} for c in cells]})
        assert await pg._count_free_plots(db) == 2          # бесплатный trial только на T1
    rs(run)


@pytest.mark.tz("C7")
def test_c7_device_signal_alone_does_not_block_new_player():
    async def run(db):
        from core import zero_trial
        reg = await _register(db)
        for uid in ("old", "new"):
            await db.users.insert_one({"id": uid, "username": uid, "balance_ton": 0.0, "bonus_balance": 0.0,
                                       "resources": {}})
            await db.user_devices.insert_one({"user_id": uid, "kind": "id", "dev": "shared-device"})
        await zero_trial.claim(db, "old", {"x": 1, "y": 1, "zone": "outer"}, "helios", 5.0, reg)
        r = await zero_trial.claim(db, "new", {"x": 2, "y": 1, "zone": "outer"}, "helios", 5.0, reg)
        assert r["is_zero_business"]
    rs(run)


@pytest.mark.tz("C7")
def test_c7_level0_tick_produces_like_level1(monkeypatch):
    async def run(db):
        bt = await _tick_env(db, monkeypatch)
        from core import zero_trial
        reg = await _register(db)
        await db.users.insert_one({"id": "z", "username": "z", "balance_ton": 0.0, "bonus_balance": 0.0,
                                   "resources": {"biomass": 40}})
        await zero_trial.claim(db, "z", {"x": 1, "y": 1, "zone": "outer"}, "helios", 5.0, reg)
        await db.businesses.update_one({"owner": "z"}, {"$set": {
            "last_tick": (NOW - MINUTE).isoformat(), "last_collection": (NOW - MINUTE).isoformat(),
            "shift_started_at": (NOW - MINUTE).isoformat(), "shift_ends_at": (NOW + timedelta(hours=5)).isoformat(),
            "expires_at": (NOW + timedelta(days=5)).isoformat()}})
        for i in range(5):
            await bt.economic_tick(now=NOW + i * MINUTE)
        u = await db.users.find_one({"id": "z"})
        # решение владельца 20.12.2026: бизнес 0 уровня производит на склад, как 1 уровень, из сырья игрока
        assert u["resources"].get("energy", 0) > 0
        assert u["resources"]["biomass"] < 40 + bc.get_consumption_breakdown("helios", 1)["biomass"]
        assert u["bonus_balance"] == 0 and u["balance_ton"] == 0
    rs(run)


# ═════════════════════════════ C8 — рефералы ═════════════════════════════

async def _referral_env(db):
    await db.users.insert_many([
        {"id": "ref", "username": "ref", "balance_ton": 0.0, "bonus_balance": 0.0, "wallet_address": "WR"},
        {"id": "buyer", "username": "buyer", "referrerId": "ref", "wallet_address": "WB",
         "balance_ton": 0.0, "bonus_balance": 0.0, "resources": {}},
    ])
    await db.promo_campaigns.insert_one({
        "id": "camp", "type": "referral_rally", "status": "active",
        "starts_at": (NOW - timedelta(days=30)).isoformat(), "ends_at": (NOW + timedelta(days=60)).isoformat(),
        "config": {"hold_days": 7, "min_real_ton": 1.5, "per_active_ton": 1.5}})


async def _receipt(db, tid, real, bonus=0.0, uid="buyer"):
    from core.referral_qualification import purchase
    await db.transactions.insert_one({"id": tid, "user_id": uid, "type": "land_purchase",
                                      "amount_ton": real + bonus, "created_at": NOW.isoformat(),
                                      **purchase({"ok": True, "from_real": real, "from_bonus": bonus}, "city")})


@pytest.mark.tz("C8")
def test_c8_free_trial_gives_no_referral_payout_or_partner_credit():
    async def run(db):
        from core import zero_trial, referral_qualification as rq
        from routes.partner_programs import land_purchase_count
        await _referral_env(db)
        await zero_trial.claim(db, "buyer", {"x": 1, "y": 1, "zone": "outer"}, "helios", 5.0, await _register(db))
        for d in (0, 8, 15):
            await rq.process(db, NOW + timedelta(days=d))
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == 0
        assert await db.qualified_referrals.count_documents({}) == 0
        assert await land_purchase_count(db, "buyer") == 0
        assert not (BACKEND / "promo_service.py").read_text().count("def maybe_pay_activation_bonus")
    rs(run)


@pytest.mark.tz("C8")
def test_c8_independent_real_buyer_qualifies_once_after_hold_even_with_20_retries():
    async def run(db):
        from core import referral_qualification as rq
        from routes.partner_programs import land_purchase_count
        await _referral_env(db)
        await _receipt(db, "t1", 2.0)
        await rq.evaluate(db, "t1", NOW)
        assert (await db.transactions.find_one({"id": "t1"}))["qualification_state"] == "hold"
        await rq.evaluate(db, "t1", NOW + timedelta(days=3))
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == 0      # hold period
        res = await asyncio.gather(*(rq.evaluate(db, "t1", NOW + timedelta(days=8)) for _ in range(20)),
                                   return_exceptions=True)
        assert not [e for e in res if isinstance(e, Exception)], res
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == pytest.approx(1.5)
        assert await db.qualified_referrals.count_documents({"user_id": "buyer"}) == 1
        assert await db.transactions.count_documents({"type": "referral_activation_bonus"}) == 1
        await _receipt(db, "t2", 3.0)                                              # повторная покупка/webhook
        await rq.evaluate(db, "t2", NOW)
        await rq.evaluate(db, "t2", NOW + timedelta(days=9))
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == pytest.approx(1.5)
        assert await land_purchase_count(db, "buyer") >= 1
    rs(run)


@pytest.mark.tz("C8")
def test_c8_refund_in_hold_bonus_payment_and_linked_accounts_do_not_pay():
    async def run(db):
        from core import referral_qualification as rq
        await _referral_env(db)
        await _receipt(db, "refund", 2.0)
        await rq.evaluate(db, "refund", NOW)
        await db.transactions.update_one({"id": "refund"}, {"$set": {"refunded": True}})
        await rq.evaluate(db, "refund", NOW + timedelta(days=8))
        assert (await db.transactions.find_one({"id": "refund"}))["qualification_state"] == "cancelled"
        await _receipt(db, "bonus", 0.0, 5.0)                                     # оплата бонусом
        await rq.evaluate(db, "bonus", NOW)
        assert (await db.transactions.find_one({"id": "bonus"}))["qualification_state"] == "excluded"
        await db.users.update_one({"id": "buyer"}, {"$set": {"wallet_address": "WR"}})   # связанный аккаунт
        await _receipt(db, "linked", 2.0)
        await rq.evaluate(db, "linked", NOW)
        await rq.evaluate(db, "linked", NOW + timedelta(days=8))
        assert (await db.transactions.find_one({"id": "linked"}))["qualification_state"] == "review"
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == 0
        assert await db.qualified_referrals.count_documents({}) == 0
    rs(run)


# ═════════════════════════════ C9 — real/bonus split по всем каналам ═════════════════════════════

SPLITS = {"real100": (0.03, 0.0), "bonus100": (0.0, 0.03), "mix40_60": (0.012, 0.018)}


@pytest.mark.tz("C9")
@pytest.mark.parametrize("name", list(SPLITS))
def test_c9_p2p_market_buy_twenty_buyers_keep_split(monkeypatch, name):
    """8.2: 20 одновременных покупок одного лота; 100% real, 100% bonus, 40/60."""
    real, bonus = SPLITS[name]

    async def run(db):
        buyers = {f"b{i:02d}": (real, bonus) for i in range(20)}
        s = await market_env(db, monkeypatch, buyers)
        await db.market_listings.insert_one(lot(amount=10))
        res = await asyncio.gather(*(s.buy_from_market(
            s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="r"), user(b)) for b in buyers),
            return_exceptions=True)
        ok = [r for r in res if isinstance(r, dict)]
        assert len(ok) == 1
        tx = await db.transactions.find_one({"tx_type": "market_purchase"})
        assert tx["paid_real"] == pytest.approx(real) and tx["paid_bonus"] == pytest.approx(bonus)
        got_real, got_bonus = await seller_delta(db)
        assert_split(real, bonus, got_real, got_bonus)
        assert tx["seller_real"] == pytest.approx(got_real, abs=1e-9)
        # real никого не вырос сверх real, который заплатили
        real_after = await total(db.users, "balance_ton")
        assert real_after <= sum(r for r, _ in buyers.values()) + 1e-9
        await assert_no_negatives(db)
    rs(run)


@pytest.mark.tz("C9")
def test_c9_same_request_twenty_retries_do_not_double_credit(monkeypatch):
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.012, 0.018)})
        await db.market_listings.insert_one(lot(amount=20))
        req = s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="same")
        res = await asyncio.gather(*(s.buy_from_market(req, user("a")) for _ in range(20)), return_exceptions=True)
        ok = [r for r in res if isinstance(r, dict)]
        assert ok, res
        assert await db.transactions.count_documents({"tx_type": "market_purchase"}) == 1
        assert (await db.market_listings.find_one({"id": "L"}))["amount"] == 10
        got_real, got_bonus = await seller_delta(db)
        assert_split(0.012, 0.018, got_real, got_bonus)
        before = await seller_delta(db)
        assert (await s.buy_from_market(req, user("a")))["operation_id"] == ok[0]["operation_id"]
        assert await seller_delta(db) == before
    rs(run)


@pytest.mark.tz("C9")
def test_c9_round_trip_a_b_a_with_linked_accounts_creates_no_real(monkeypatch):
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.0, 0.05)})
        await db.users.update_many({"id": {"$in": ["a", "s"]}}, {"$set": {"wallet_address": "same-wallet"}})
        await db.users.update_one({"id": "s"}, {"$set": {"balance_ton": 0.0, "resources": {"energy": 10}}})
        await db.users.update_one({"id": "a"}, {"$set": {"resources": {"energy": 10}}})
        await db.market_listings.insert_many([lot("AB", seller="s", amount=10),
                                              lot("BA", seller="a", amount=5, business="biz-a")])
        real_before = await total(db.users, "balance_ton")
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="AB", amount=10, request_id="1"), user("a"))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="BA", amount=5, request_id="2"), user("s"))
        real_after = await total(db.users, "balance_ton")
        assert real_after <= real_before + 1e-9
        assert (await db.users.find_one({"id": "a"}))["balance_ton"] == 0
        assert (await db.users.find_one({"id": "s"}))["balance_ton"] == 0
        await assert_no_negatives(db)
    rs(run)


@pytest.mark.tz("C9")
def test_c9_spot_order_book_fill_keeps_40_60_split(monkeypatch):
    import spot_market as sm
    from core import atomic

    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.012, 0.018)})
        await db.market_listings.insert_one(lot(amount=10))
        monkeypatch.setattr(sm, "_db", atomic.Database(db))
        monkeypatch.setattr(sm, "_room_units", AsyncMock(return_value=1000))
        monkeypatch.setattr(sm, "_owns_real_business", AsyncMock(return_value=True))
        app = FastAPI()
        app.include_router(sm.create_router(lambda: SimpleNamespace(id="a", username="a", wallet_address=None)))
        body = {"side": "buy", "order_type": "limit", "price": "3.00", "resource_id": "energy", "amount": 10,
                "request_id": "spot"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            r = await api.post("/market/order", json=body)
            assert r.status_code == 200, r.text
        got_real, got_bonus = await seller_delta(db)
        assert_split(0.012, 0.018, got_real, got_bonus)
        await assert_no_negatives(db, ("users", "wallet_accounts", "businesses", "market_orders"))
    rs(run)


@pytest.mark.tz("C9")
def test_c9_land_resale_keeps_40_60_split(monkeypatch):
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.4, 0.6)})
        await db.plots.insert_one({"id": "plot", "owner": "s", "city_id": "c", "x": 1, "y": 2})
        row = await s.create_land_listing(s.LandListingRequest(plot_id="plot", price=1), user("s"))
        await s.buy_land_from_market(s.BuyLandRequest(listing_id=row["listing"]["id"]), user("a"))
        sale = await db.transactions.find_one({"type": "land_purchase"})
        assert sale["paid_real"] == pytest.approx(0.4) and sale["paid_bonus"] == pytest.approx(0.6)
        got_real, got_bonus = await seller_delta(db)
        assert_split(0.4, 0.6, got_real, got_bonus)
    rs(run)


@pytest.mark.tz("C9")
def test_c9_bonus_funded_sale_gives_no_real_to_referrer_b2b_patron_or_lender(monkeypatch):
    """Рефералы, B2B, налоговая гавань и удержание кредита считаются только от real-части."""
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.0, 0.5)})
        await db.users.update_one({"id": "s"}, {"$set": {"referrerId": "r", "b2b_partner_id": "bp",
                                                         "balance_ton": 1.0}})
        await db.users.insert_many([{"id": "r", "balance_ton": 0.0, "bonus_balance": 0.0},
                                    {"id": "patron", "balance_ton": 0.0, "bonus_balance": 0.0}])
        await db.b2b_partners.insert_one({"id": "bp", "yield_percent": 100})
        await db.credits.insert_one({"id": "debt", "borrower_id": "s", "remaining": 5.0, "status": "active",
                                     "salary_deduction_percent": 0.5, "amount": 5.0, "interest_rate": 0.0})
        await db.contracts.insert_one({"id": "haven", "status": "active", "type": "tax_haven",
                                       "patron_id": "patron", "tax_rate": 0.5})
        await db.businesses.update_one({"id": "biz-s"}, {"$set": {"contract_id": "haven"}})
        await db.market_listings.insert_one(lot(amount=100, price=0.003))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=100, request_id="x"), user("a"))
        seller = await db.users.find_one({"id": "s"})
        assert seller["balance_ton"] == pytest.approx(1.0)              # real продавца не тронут и не вырос
        assert seller["bonus_balance"] > 0
        assert (await db.users.find_one({"id": "r"}))["balance_ton"] == 0
        assert (await db.users.find_one({"id": "patron"}))["balance_ton"] == 0
        assert (await db.credits.find_one({"id": "debt"}))["remaining"] == 5.0
        assert (await db.b2b_partners.find_one({"id": "bp"})).get("earn_total", 0) == 0
    rs(run)


@pytest.mark.tz("C9")
def test_c9_mixed_sale_deductions_never_exceed_real_part(monkeypatch):
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.12, 0.18)})
        await db.users.update_one({"id": "s"}, {"$set": {"referrerId": "r"}})
        await db.users.insert_many([{"id": "r", "balance_ton": 0.0, "bonus_balance": 0.0},
                                    {"id": "patron", "balance_ton": 0.0, "bonus_balance": 0.0}])
        await db.credits.insert_one({"id": "debt", "borrower_id": "s", "remaining": 5.0, "status": "active",
                                     "salary_deduction_percent": 0.5, "amount": 5.0, "interest_rate": 0.0})
        await db.contracts.insert_one({"id": "haven", "status": "active", "type": "tax_haven",
                                       "patron_id": "patron", "tax_rate": 0.5})
        await db.businesses.update_one({"id": "biz-s"}, {"$set": {"contract_id": "haven"}})
        await db.market_listings.insert_one(lot(amount=100))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=100, request_id="x"), user("a"))
        tx = await db.transactions.find_one({"tx_type": "market_purchase"})
        assert_split(0.12, 0.18, tx["seller_real"], tx["seller_bonus"])
        ref = await db.users.find_one({"id": "r"})
        assert ref["balance_ton"] + ref.get("bonus_balance", 0) <= tx["tax_real"] + 1e-9
        credit = 5.0 - (await db.credits.find_one({"id": "debt"}))["remaining"]
        patron = (await db.users.find_one({"id": "patron"}))["balance_ton"]
        assert credit + patron <= tx["seller_real"] + 1e-9
        await assert_no_negatives(db)
    rs(run)


@pytest.mark.tz("C9")
def test_c9_city_buyback_of_bonus_bought_goods_pays_bonus(monkeypatch):
    from core import wallet

    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.012, 0.018)})
        await db.wallet_accounts.insert_one({"_id": wallet.key("account", "treasury:city", "real"),
                                             "account": "treasury:city", "asset": "real", "available": 10**7})
        await db.market_listings.insert_one(lot(amount=10))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="x"), user("a"))
        await db.users.update_one({"id": "a"}, {"$inc": {"resources.energy": -10}})
        await db.market_listings.insert_one(lot("A2", seller="a", amount=10, business="biz-a"))
        before = await db.users.find_one({"id": "a"})
        admin = SimpleNamespace(id="admin", username="admin")
        await s.admin_buyout_execute(s.AdminBuyoutExecute(items=[{"listing_id": "A2", "amount": 10}],
                                                          request_id="buy"), admin)
        after = await db.users.find_one({"id": "a"})
        assert after["balance_ton"] == pytest.approx(before["balance_ton"])
        assert after["bonus_balance"] > before["bonus_balance"]
    rs(run)


@pytest.mark.tz("C9", "C7")
def test_c9_level0_seller_paid_real_gets_bonus_only(monkeypatch):
    """Действующее правило: продавец с бизнесом 0 уровня получает оплату на bonus."""
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.03, 0.0)}, seller_level=0)
        await db.market_listings.insert_one(lot(amount=10))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="x"), user("a"))
        got_real, got_bonus = await seller_delta(db)
        assert got_real == 0 and got_bonus > 0
    rs(run)


@pytest.mark.tz("C9")
def test_c9_level0_seller_conversion_keeps_real_ledger_balanced(monkeypatch):
    """8.1: каждое изменение real — с проводкой. Real покупателя = real продавца + real в platform_ledger."""
    async def run(db):
        s = await market_env(db, monkeypatch, {"a": (0.3, 0.0)}, seller_level=0)
        await db.market_listings.insert_one(lot(amount=100))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=100, request_id="x"), user("a"))
        paid_real = 0.3 - (await db.users.find_one({"id": "a"}))["balance_ton"]
        seller_real, _ = await seller_delta(db)
        ledger_real = await total(db.platform_ledger, "real_ton")
        assert paid_real == pytest.approx(seller_real + ledger_real, abs=1e-6), (paid_real, seller_real, ledger_real)
    rs(run)


@pytest.mark.tz("C9", "C7")
def test_c9_owner_rule_level1_seller_paid_in_the_buyers_asset(monkeypatch):
    """Решение владельца (20.12.2026): продавец с бизнесом 1+ уровня получает теми деньгами, какими заплатили, —
    даже если покупатель владеет бизнесом 0 уровня (его реальные деньги остаются реальными)."""
    async def run(db):
        s = await market_env(db, monkeypatch, {})
        await db.users.insert_one({"id": "z", "username": "z", "balance_ton": 0.03, "bonus_balance": 0.0,
                                   "resources": {}})
        await db.businesses.insert_one({"id": "biz-z", "owner": "z", "level": 0, "is_zero_business": True,
                                        "business_type": "helios"})
        await db.market_listings.insert_one(lot(amount=10))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="x"), user("z"))
        got_real, got_bonus = await seller_delta(db)
        assert got_real > 0 and got_bonus == 0, (got_real, got_bonus)
    rs(run)


# ═════════════════════════════ C10 — сезонные очки ═════════════════════════════

def _trade(i, buyer, seller, real=1.0, qty=10, price_city=100, risk=None, **kw):
    return {"id": f"t{i}", "tx_type": "market_purchase", "status": "completed", "buyer_id": buyer,
            "seller_id": seller, "resource_amount": qty, "paid_real": real, "paid_bonus": 0.0, "amount_ton": real,
            "season_trade": {"season_id": "S", "price_city": price_city, "risk": risk, "buy": 1, "sell": 1}, **kw}


def _points(result):
    return {u: b + s for u, (b, s, _) in result.items()}


@pytest.mark.tz("C10")
def test_c10_pair_and_ring_of_ten_cannot_concentrate_points():
    from core.season_market import scores
    pair = [_trade(i, "A", "B") for i in range(50)] + [_trade(100 + i, "B", "A") for i in range(50)]
    oneway = [_trade(200 + i, "C", "D") for i in range(100)]
    ring = [_trade(300 + k * 10 + j, f"R{k}", f"R{(k + 1) % 10}") for k in range(10) for j in range(10)]
    honest = [_trade(1000 + h * 100 + j, f"H{h}", f"S{h}_{j % 10}") for h in range(20) for j in range(10)]
    res, stats = scores(pair + oneway + ring + honest, {})
    pts = _points(res)
    total = sum(pts.values())
    cheaters = sum(v for u, v in pts.items() if u[0] in "ABCDR")
    assert total > 0
    # один контрагент ≤ 10% очков участника → «пара» и «кольцо» не набирают зачётных очков
    assert cheaters <= 0.10 * total, (cheaters, total, stats)
    assert all(pts.get(f"R{k}", 0) == 0 for k in range(10))


@pytest.mark.tz("C10")
def test_c10_independent_counterparties_keep_points_and_linked_trades_excluded():
    from core.season_market import scores
    honest = [_trade(i, "H", f"S{i % 10}") for i in range(100)]
    res, _ = scores(honest, {})
    assert res["H"][0] == 100 * 100                       # 100 сделок × 1 real × rate 1 × 100
    linked = [_trade(500 + i, "L", f"X{i % 10}", risk="wallet") for i in range(100)]
    res2, stats = scores(linked, {})
    assert res2.get("L", (0, 0, 0))[0] == 0 and stats.get("linked") == 100


@pytest.mark.tz("C10")
def test_c10_snapshot_marks_linked_and_referral_trades():
    async def run(db):
        from core import season_market
        season = {"id": "S", "starts_at": (NOW - timedelta(days=1)).isoformat(),
                  "ends_at": (NOW + timedelta(days=1)).isoformat(),
                  "sources": {"market_buy": {"on": True, "rate": 1}, "market_sell": {"on": True, "rate": 1}}}
        await db.users.insert_many([{"id": "a", "wallet_address": "W"}, {"id": "b", "wallet_address": "W"},
                                    {"id": "c", "referrerId": "d"}, {"id": "d"}])
        for buyer, seller in (("a", "b"), ("c", "d")):
            tx = {"buyer_id": buyer, "seller_id": seller, "resource_type": "energy", "paid_real": 1.0,
                  "created_at": NOW.isoformat()}
            await season_market.snapshot(db, season, tx)
            assert tx["season_trade"]["risk"], (buyer, seller)
    rs(run)


@pytest.mark.tz("C10")
def test_c10_refunded_trade_rolls_back_points_on_rebuild():
    async def run(db):
        from core import season_market
        await db.seasons.insert_one({"id": "S", "status": "published"})
        await db.transactions.insert_many([_trade(i, "H", f"S{i % 10}") for i in range(20)])
        await season_market.rebuild(db, {"id": "S"})
        p1 = (await db.season_points.find_one({"season_id": "S", "user_id": "H"}))["points"]
        assert p1 == pytest.approx(20.0)
        await db.transactions.update_many({"id": {"$in": [f"t{i}" for i in range(10)]}}, {"$set": {"refunded": True}})
        await season_market.rebuild(db, {"id": "S"})
        p2 = (await db.season_points.find_one({"season_id": "S", "user_id": "H"}))["points"]
        assert p2 == pytest.approx(10.0)
    rs(run)


# ═════════════════════════════ C11 — минутный тик ═════════════════════════════

@pytest.mark.tz("C11")
def test_c11_tick_reads_only_owners_with_10k_and_100k_idle_users(monkeypatch):
    async def run(db):
        bt = await _tick_env(db, monkeypatch)
        owners = 40
        await db.users.insert_many([{"id": f"o{i:03d}", "resources": {"biomass": 25}} for i in range(owners)])
        await db.businesses.insert_many([_biz(f"b{i:03d}", f"o{i:03d}") for i in range(owners)])
        populated, offset, report = 0, 0, []
        for idle in (10_000, 100_000):
            while populated < idle:
                await db.users.insert_many([{"id": f"idle{i}", "resources": {}, "balance_ton": 0}
                                            for i in range(populated, populated + 5000)])
                populated += 5000
            await db.system.profile.drop()
            await db.command("profile", 2)
            elapsed = []
            for _ in range(20):
                t0 = time.monotonic()
                r = await bt.economic_tick(now=NOW + offset * MINUTE)
                elapsed.append(time.monotonic() - t0)
                offset += 1
                assert r["status"] == "completed" and r["owners_processed"] == owners and not r["backlog"]
            await db.command("profile", 0)
            user_reads = await db.system.profile.find({"ns": f"{db.name}.users"}).to_list(None)
            examined = sum(op.get("docsExamined", 0) for op in user_reads)
            assert not [op for op in user_reads if op.get("op") == "query" and not (op.get("command") or {}).get("filter")]
            assert examined <= owners * 20 * 2, (idle, examined)     # пустые профили не читаются
            p95 = sorted(elapsed)[18]
            report.append((idle, examined, p95))
            assert user_reads, "профайлер не записал чтения users"
            assert p95 < 42                                          # интервал 60 c с запасом 30% (8.5)
        print("C11", report)
    rs(run)


@pytest.mark.tz("C11")
def test_c11_twenty_workers_one_owner_period_processed_once(monkeypatch):
    async def run(db):
        bt = await _tick_env(db, monkeypatch)
        await db.users.insert_many([{"id": f"o{i}", "resources": {"biomass": 25}} for i in range(5)])
        await db.businesses.insert_many([_biz(f"b{i}", f"o{i}") for i in range(5)])
        res = await asyncio.gather(*(bt.economic_tick(now=NOW) for _ in range(20)))
        assert sum(r.get("status") == "completed" for r in res) == 1
        assert await db.resource_transactions.count_documents({}) == 5
        assert await db.production_runs.count_documents({}) == 1
        moves = await db.resource_transactions.find({}).to_list(None)
        assert len({m["business_id"] for m in moves}) == 5
    rs(run)


@pytest.mark.tz("C11")
def test_c11_no_full_user_scan_in_production_tick_code():
    src = "\n".join((BACKEND / f).read_text() for f in ("core/production_tick.py", "core/production_batch.py"))
    assert "users.find({})" not in src and "to_list(None)" not in src and "to_list(length=None)" not in src
    tick = (BACKEND / "background_tasks.py").read_text()
    body = tick[tick.index("async def economic_tick"):tick.index("async def economic_tick") + 1500]
    assert "users.find({}" not in body
