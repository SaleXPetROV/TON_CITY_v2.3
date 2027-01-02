"""Приёмочные проверки ТЗ по пунктам высокого приоритета H1–H15.

Денежные сценарии идут на одноразовой базе replica set (tzkit.rs), число параллельных
запросов — как в разделе 8.2 ТЗ. Экономические пункты (H9–H12, H14) проверяются по
конфигурации рецептов и по опубликованным CSV симуляции Codex.
"""
import asyncio
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from tzkit import rs, assert_no_negatives

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
SIM = ROOT / "docs" / "economy_rework" / "simulation"
T3 = ("validator", "gram_bank", "dex", "casino", "arena", "incubator", "bridge")


# ───────────────────────────── общие помощники ─────────────────────────────
async def fund(db, name, units, asset="real"):
    """Счёт кошелька (treasury:city, treasury:credit, pool:...) с остатком в микроGRAM."""
    from core import wallet
    await db.wallet_accounts.insert_one({"_id": wallet.key("account", name, asset), "account": name,
                                         "asset": asset, "available": units})


async def account(db, name, asset="real"):
    from core import wallet
    row = await db.wallet_accounts.find_one({"_id": wallet.key("account", name, asset)})
    return (row or {}).get("available", 0)


async def user(db, uid):
    return await db.users.find_one({"id": uid})


async def cash(db, uids):
    return sum([(await user(db, u))["balance_ton"] for u in uids])


def listing(key="L", seller="s", amount=10, price=0.003, resource="energy", age_h=48):
    created = (datetime.now(timezone.utc) - timedelta(hours=age_h)).isoformat()
    return {"id": key, "status": "active", "resource_type": resource, "seller_id": seller,
            "price_per_unit": price, "amount": amount, "total_price": round(amount * price, 6),
            "created_at": created}


async def trade_server(db, monkeypatch):
    """server.py, подключённый к одноразовой базе; уведомления и квесты замоканы."""
    from server_parts import server
    import core.sale_notify
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    monkeypatch.setattr(server, "_get_buyer_free_warehouse", AsyncMock(return_value=100000))
    await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
    return server


async def settle_all(coros):
    return await asyncio.gather(*coros, return_exceptions=True)


def ok(results):
    return [r for r in results if not isinstance(r, BaseException)]


def errors(results):
    return [r for r in results if isinstance(r, BaseException)]


# ═════════════════════════════════ H1 ═════════════════════════════════
async def _tender(db, cid, buyer, seller, qty=10, price=10, tid=None):
    """Тендер и принятый контракт: резерв покупателя 2 дня, продавца 1 день (core.tender_escrow)."""
    from core import tender_escrow as te
    tid = tid or "t-" + cid
    await db.tenders.insert_one({"id": tid, "buyer_id": buyer, "total_amount_needed": qty * 10,
                                 "current_filled_amount": 0, "status": "OPEN", "resource_type": "energy"})
    await db.tender_contracts.insert_one({
        "id": cid, "buyer_id": buyer, "seller_id": seller, "seller_business_id": "biz-" + seller,
        "tender_id": tid, "daily_amount": qty, "resource_type": "energy", "status": "PROPOSED",
        "price_per_unit": price, "tax_rate": .1, "payment_hour": 0})
    await te.accept(db, cid, buyer)


async def _reserves_match(db, uids):
    """Счётчик резерва в кошельке == сумма депозитов активных контрактов (ТЗ H1)."""
    from frozen_tenders import actual_reserved, city_to_micro
    for uid in uids:
        u = await user(db, uid)
        live = await actual_reserved(db, uid)
        assert u.get("tender_reserved_micro", 0) == live, (uid, u.get("tender_reserved_micro"), live)
        assert city_to_micro(u.get("frozen_city_for_tenders", 0)) == live, uid
        assert live >= 0


@pytest.mark.tz("H1")
def test_h1_twenty_parallel_breaks_from_both_sides_one_transition(monkeypatch):
    from routes import tenders
    import frozen_tenders

    async def run(db):
        await db.users.insert_many([{"id": u, "balance_ton": 10.0, "resources": {"energy": 50}}
                                    for u in ("b", "s", "s2")])
        await _tender(db, "c", "b", "s")          # ломаем
        await _tender(db, "keep", "b", "s2")      # второй контракт покупателя — его резерв трогать нельзя
        monkeypatch.setattr(tenders, "db", db)
        for fn in ("_emit_ws", "_contract_notify"):
            monkeypatch.setattr(tenders, fn, AsyncMock())
        before = await cash(db, ("b", "s", "s2"))

        async def hit(uid):
            return await tenders.break_contract("c", SimpleNamespace(reason="stop"), SimpleNamespace(id=uid))

        results = await settle_all([hit("b" if i % 2 else "s") for i in range(20)])
        wins = ok(results)
        assert len(wins) == 1, results
        assert all(isinstance(e, HTTPException) and e.status_code in (400, 409) for e in errors(results))
        c = await db.tender_contracts.find_one({"id": "c"})
        assert c["status"] == "BROKEN"
        # один штраф: одна запись комиссии платформы и одна проводка разрыва
        assert await db.platform_ledger.count_documents({"kind": "tender_penalty"}) == 1
        assert await db.tender_reserve_journal.count_documents({"contract_id": "c", "change_micro": {"$lt": 0}}) == 2
        after = await cash(db, ("b", "s", "s2"))
        fee = sum(r["ton"] for r in await db.platform_ledger.find({}).to_list(None))
        assert after == pytest.approx(before - fee, abs=1e-9)
        # второй контракт по-прежнему держит резерв покупателя; суммы сходятся
        assert (await db.tender_contracts.find_one({"id": "keep"}))["status"] == "ACTIVE"
        await _reserves_match(db, ["b", "s", "s2"])
        counts = await frozen_tenders.reconcile_all(db)
        assert counts["drift"] == counts["underfunded"] == counts["invalid_contract"] == 0, counts
        await assert_no_negatives(db)

    rs(run)


@pytest.mark.tz("H1")
def test_h1_negative_frozen_is_inconsistency_not_extra_balance():
    from core.balance import debit_user_split
    from core import tender_escrow as te
    import frozen_tenders

    async def run(db):
        await db.users.insert_one({"id": "p", "balance_ton": 10.0, "frozen_city_for_tenders": -2000})
        paid = await debit_user_split(db, {"id": "p"}, 11, use_bonus=False)
        assert not paid["ok"], paid                      # −2 GRAM «заморозки» не превращается в доступные деньги
        assert (await user(db, "p"))["balance_ton"] == 10.0
        counts = await frozen_tenders.reconcile_all(db)
        assert counts["ok"] == 0, counts                 # сверка видит несогласованность
        # и разрыв контракта с битым резервом блокируется
        await db.users.insert_many([{"id": u, "balance_ton": 10.0} for u in ("b", "s")])
        await _tender(db, "c", "b", "s")
        await db.users.update_one({"id": "b"}, {"$set": {"frozen_city_for_tenders": -5}})
        with pytest.raises(HTTPException) as exc:
            await te.terminate(db, "c", "seller", "manual", actor="s")
        assert exc.value.status_code == 409
        assert (await db.tender_contracts.find_one({"id": "c"}))["status"] == "ACTIVE"

    rs(run)


# ═════════════════════════════════ H2 ═════════════════════════════════
async def _buyer_with_reserve(db):
    """Баланс 10 GRAM, из них 7 GRAM — резерв тендера (2 дня по 3,5 GRAM)."""
    await db.users.insert_many([{"id": "p", "balance_ton": 10.0}, {"id": "s", "balance_ton": 10.0}])
    await _tender(db, "c", "p", "s", qty=35, price=100)
    assert (await user(db, "p"))["tender_reserved_micro"] == 7_000_000


@pytest.mark.tz("H2")
def test_h2_parallel_withdraw_and_purchase_cannot_spend_tender_reserve():
    from core.balance import debit_user_split, submit_withdrawal

    async def run(db):
        await _buyer_with_reserve(db)
        withdrawals = [submit_withdrawal(db, "p", 3, {"id": f"w{i}", "tx_type": "withdrawal", "status": "pending",
                                                       "amount_ton": 3, "to_address": "EQ-test"})
                       for i in range(10)]
        purchases = [debit_user_split(db, {"id": "p"}, 3, use_bonus=False) for _ in range(10)]
        results = await settle_all(withdrawals + purchases)
        spent = len(ok(results[:10])) + sum(1 for r in results[10:] if isinstance(r, dict) and r.get("ok"))
        assert spent == 1, results
        u = await user(db, "p")
        assert u["balance_ton"] == pytest.approx(7.0)
        assert u["tender_reserved_micro"] == 7_000_000
        # остаток ровно равен резерву: ни вывод, ни покупка, ни перевод кошелька его не трогают
        with pytest.raises(HTTPException):
            await submit_withdrawal(db, "p", 0.01, {"id": "w-last", "tx_type": "withdrawal", "status": "pending",
                                                    "amount_ton": 0.01})
        assert not (await debit_user_split(db, {"id": "p"}, 0.01, use_bonus=False))["ok"]
        from core import wallet
        with pytest.raises(HTTPException):
            await wallet.transfer(db, "spend-reserve", "real", wallet.user("p"), "fees:test", 1, "test", "x")
        assert (await user(db, "p"))["balance_ton"] == pytest.approx(7.0)
        await assert_no_negatives(db)

    rs(run)


@pytest.mark.tz("H2")
def test_h2_cancelled_withdrawal_refunded_exactly_once(monkeypatch):
    import withdrawals
    import core.notify
    from core.balance import submit_withdrawal

    async def run(db):
        monkeypatch.setattr(core.notify, "notify_user_background", Mock())
        monkeypatch.setattr(withdrawals, "update_admin_card", AsyncMock())
        await _buyer_with_reserve(db)
        await submit_withdrawal(db, "p", 3, {"id": "w", "tx_type": "withdrawal", "status": "pending",
                                             "amount_ton": 3, "to_address": "EQ-test"})
        assert (await user(db, "p"))["balance_ton"] == pytest.approx(7.0)
        results = await settle_all([withdrawals.reject(db, "w") for _ in range(20)])
        assert len(ok(results)) == 1, results
        assert (await user(db, "p"))["balance_ton"] == pytest.approx(10.0)
        assert (await db.transactions.find_one({"id": "w"}))["status"] == "rejected"

    rs(run)


@pytest.mark.tz("H2")
def test_h2_tender_release_returns_reserve_once_and_frees_funds():
    from core import tender_escrow as te
    from core.balance import debit_user_split

    async def run(db):
        await _buyer_with_reserve(db)
        results = await settle_all([te.terminate(db, "c", "buyer", "manual", actor="p") for _ in range(20)])
        fresh = [r for r in ok(results) if r[1]]
        assert len(fresh) == 1, results
        u = await user(db, "p")
        assert u["tender_reserved_micro"] == 0
        # штраф 1 дня (3,5) списан один раз, остальное снова доступно
        assert u["balance_ton"] == pytest.approx(6.5)
        assert (await debit_user_split(db, {"id": "p"}, 6.5, use_bonus=False))["ok"]
        await assert_no_negatives(db)

    rs(run)


# ═════════════════════════════════ H3 ═════════════════════════════════
async def _buyout_seed(db, monkeypatch, budget_city):
    # Owner's rule (20 Dec 2026): the City pays for goods in bonus only, so the buyout budget is the City's
    # daily bonus budget (bonus_daily_cap_city), not the treasury.
    import market_maker as mm
    s = await trade_server(db, monkeypatch)
    await db.users.insert_many([{"id": "s", "balance_ton": 0.0, "bonus_balance": 0.0}])
    await db.businesses.insert_one({"id": "bs", "level": 1, "owner": "s", "business_type": "helios"})
    await db.market_listings.insert_one(listing("L", amount=10))
    await fund(db, "treasury:city", 1_000_000)
    await mm.save_config(db, {"bonus_daily_cap_city": budget_city})
    return s


async def _bonus_spent(db):
    import market_maker as mm
    return float((await db.mm_daily.find_one({"day": mm._day()}) or {}).get("bonus_spent_ton", 0) or 0)


@pytest.mark.tz("H3")
def test_h3_fifty_parallel_execute_same_request_pays_once(monkeypatch):
    async def run(db):
        s = await _buyout_seed(db, monkeypatch, 1000)
        admin = SimpleNamespace(id="admin", username="admin", email=None)
        req = s.AdminBuyoutExecute(items=[{"listing_id": "L", "amount": 5}], request_id="click")
        results = await settle_all([s.admin_buyout_execute(req, admin) for _ in range(50)])
        assert not errors(results), errors(results)[:3]
        assert all(r == results[0] for r in results)
        assert await db.transactions.count_documents({"tx_type": "market_purchase"}) == 1
        assert (await db.market_listings.find_one({"id": "L"}))["amount"] == 5
        assert await account(db, "treasury:city") == 1_000_000            # real из казны не тратится
        assert await _bonus_spent(db) == pytest.approx(0.015)              # бюджет списан один раз
        seller = await user(db, "s")
        paid = seller["bonus_balance"]
        assert seller["balance_ton"] == 0 and 0 < paid <= 0.015
        # повтор после успеха — сохранённый результат без новой выплаты
        assert await s.admin_buyout_execute(req, admin) == results[0]
        assert (await user(db, "s"))["bonus_balance"] == paid
        assert await _bonus_spent(db) == pytest.approx(0.015)
        await assert_no_negatives(db)

    rs(run)


@pytest.mark.tz("H3")
def test_h3_parallel_distinct_requests_never_oversell_or_overpay(monkeypatch):
    async def run(db):
        s = await _buyout_seed(db, monkeypatch, 1000)
        admin = SimpleNamespace(id="admin", username="admin", email=None)
        reqs = [s.AdminBuyoutExecute(items=[{"listing_id": "L", "amount": 5}], request_id=f"r{i}")
                for i in range(20)]
        results = await settle_all([s.admin_buyout_execute(r, admin) for r in reqs])
        assert len(ok(results)) == 2, results           # 10 единиц / 5 = ровно две продажи
        assert all(isinstance(e, HTTPException) for e in errors(results))
        assert await db.transactions.count_documents({"tx_type": "market_purchase"}) == 2
        assert (await db.market_listings.find_one({"id": "L"}))["amount"] == 0
        assert await account(db, "treasury:city") == 1_000_000
        assert await _bonus_spent(db) == pytest.approx(0.030)
        assert (await user(db, "s"))["bonus_balance"] <= 0.030 + 1e-9
        await assert_no_negatives(db)

    rs(run)


@pytest.mark.tz("H3")
def test_h3_insufficient_budget_never_completes(monkeypatch):
    async def run(db):
        s = await _buyout_seed(db, monkeypatch, 10)          # бюджет 10 $CITY = 0,01 GRAM < 0,015
        admin = SimpleNamespace(id="admin", username="admin", email=None)
        req = s.AdminBuyoutExecute(items=[{"listing_id": "L", "amount": 5}], request_id="poor")
        results = await settle_all([s.admin_buyout_execute(req, admin) for _ in range(20)])
        assert len(errors(results)) == 20
        assert not await db.operation_receipts.count_documents({"status": "completed"})
        assert not await db.transactions.count_documents({})
        assert (await db.market_listings.find_one({"id": "L"}))["amount"] == 10
        seller = await user(db, "s")
        assert seller["balance_ton"] == 0 and seller["bonus_balance"] == 0
        assert await _bonus_spent(db) == 0
        # после увеличения бюджета тот же request_id исполняется (провал не был запомнен как completed)
        import market_maker as mm
        await mm.save_config(db, {"bonus_daily_cap_city": 1000})
        assert (await s.admin_buyout_execute(req, admin))["status"] == "completed"

    rs(run)


# ═════════════════════════════════ H4 ═════════════════════════════════
@pytest.mark.tz("H4")
def test_h4_retired_resale_endpoints_change_nothing(monkeypatch):
    import httpx
    from fastapi import FastAPI

    async def run(db):
        from server_parts import server
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_many([{"id": "buyer", "balance_ton": 100.0}, {"id": "seller", "balance_ton": 0.0}])
        await db.plots.insert_one({"id": "p1", "owner": "seller", "is_resale": True, "resale_price": 1.0})
        app = FastAPI()
        app.include_router(server.api_router)
        app.dependency_overrides[server.get_current_user] = lambda: SimpleNamespace(id="buyer", wallet_address=None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            rs_ = await asyncio.gather(*(api.post("/api/plots/buy-resale/p1") for _ in range(100)))
            rs2 = await asyncio.gather(*(api.post("/api/plots/resale", json={"plot_id": "p1", "price": 2})
                                         for _ in range(10)))
        assert {r.status_code for r in rs_ + rs2} == {410}
        assert (await db.plots.find_one({"id": "p1"}))["owner"] == "seller"
        assert (await user(db, "buyer"))["balance_ton"] == 100.0
        assert not await db.transactions.count_documents({})

    rs(run)


async def _land_race(db, monkeypatch, n=100):
    s = await trade_server(db, monkeypatch)
    monkeypatch.setattr(s, "_notify_after_commit", AsyncMock(), raising=False)
    buyers = [f"u{i}" for i in range(n)]
    await db.users.insert_many([{"id": b, "balance_ton": 5.0, "bonus_balance": 0.0} for b in buyers]
                               + [{"id": "seller", "balance_ton": 0.0}])
    await db.plots.insert_one({"id": "p1", "owner": "seller", "on_sale": True, "listing_id": "LL",
                               "x": 1, "y": 1, "island_id": "ton_island"})
    await db.land_listings.insert_one({"id": "LL", "plot_id": "p1", "status": "active", "price": 1.0,
                                       "seller_id": "seller", "x": 1, "y": 1, "tax_amount": 0.1,
                                       "seller_receives": 0.9, "created_at": datetime.now(timezone.utc).isoformat()})
    results = await settle_all([s.buy_land_from_market(s.BuyLandRequest(listing_id="LL"),
                                                       SimpleNamespace(id=b, wallet_address=None))
                                for b in buyers])
    return buyers, results


@pytest.mark.tz("H4")
def test_h4_hundred_buyers_one_land_listing_one_owner_one_debit(monkeypatch):
    async def run(db):
        buyers, results = await _land_race(db, monkeypatch)
        assert len(ok(results)) == 1, [repr(e) for e in errors(results)[:3]]
        assert all(isinstance(e, HTTPException) and 400 <= e.status_code < 500 for e in errors(results))
        winner = (await db.plots.find_one({"id": "p1"}))["owner"]
        assert winner in buyers
        debited = [b for b in buyers if (await user(db, b))["balance_ton"] != 5.0]
        assert debited == [winner]
        assert (await user(db, winner))["balance_ton"] == pytest.approx(4.0)
        # owner's rule: a seller of bare land with no business is paid on the bonus balance, once
        seller = await user(db, "seller")
        assert seller["balance_ton"] == 0.0 and seller.get("bonus_balance") == pytest.approx(0.9)
        assert await db.transactions.count_documents({"type": "land_purchase"}) == 1
        await assert_no_negatives(db)

    rs(run)


@pytest.mark.tz("H4")
def test_h4_losing_buyers_get_409_conflict(monkeypatch):
    """ТЗ H4/8.2: «остальные получают 409 / конфликт без списания»."""
    async def run(db):
        _, results = await _land_race(db, monkeypatch, n=20)
        codes = {e.status_code for e in errors(results) if isinstance(e, HTTPException)}
        assert codes == {409}, {repr(e) for e in errors(results)}

    rs(run)


# ═════════════════════════════════ H5 ═════════════════════════════════
def _minigame_app(db, monkeypatch, uid="u"):
    import games_hub
    from fastapi import FastAPI
    import minigames
    monkeypatch.setattr(games_hub, "sorter_on", AsyncMock(return_value=True))

    async def me():
        return SimpleNamespace(id=uid)
    app = FastAPI()
    app.include_router(minigames.create_minigames_router(db, me, me))
    return app


@pytest.mark.tz("H5")
def test_h5_seed_not_revealed_to_client_before_finish(monkeypatch):
    import httpx

    async def run(db):
        await db.users.insert_one({"id": "u", "balance_ton": 0})
        app = _minigame_app(db, monkeypatch)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            r = await api.post("/api/minigames/sorter/start")
        assert r.status_code == 200, r.text
        stored = await db.minigame_sessions.find_one({"id": r.json()["session_id"]})
        seed = str(stored["seed"])
        # commit-reveal: до конца игры клиент видит только обязательство, но не seed
        assert "seed" not in r.json() and seed not in r.text, r.json()

    rs(run)


@pytest.mark.tz("H5")
def test_h5_twenty_parallel_finish_one_claim(monkeypatch):
    import httpx

    async def run(db):
        await db.users.insert_one({"id": "u", "balance_ton": 0})
        app = _minigame_app(db, monkeypatch)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            sid = (await api.post("/api/minigames/sorter/start")).json()["session_id"]
            rs_ = await asyncio.gather(*(api.post("/api/minigames/sorter/finish",
                                                  json={"session_id": sid, "actions": []}) for _ in range(20)))
        codes = sorted(r.status_code for r in rs_)
        assert codes.count(200) == 1 and set(codes) <= {200, 409}, codes
        assert await db.minigame_sessions.count_documents({"id": sid, "status": "done"}) == 1

    rs(run)


@pytest.mark.tz("H5")
def test_h5_twenty_parallel_open_one_reward(monkeypatch):
    import minigame_rewards as mr
    from core import warehouse

    async def run(db):
        monkeypatch.setattr(warehouse, "user_warehouse", AsyncMock(return_value={"free": 10 ** 6}))
        await db.users.insert_one({"id": "u", "resources": {}})
        await db.mg_containers.insert_one({"id": "c", "is_active": True, "rolls": 1,
                                           "rows": [{"kind": "resource", "resource": "energy", "weight": 1,
                                                     "min": 5, "max": 5}]})
        await db.mg_user_containers.insert_one({"id": "uc", "user_id": "u", "container_id": "c",
                                                "status": "unopened"})
        results = await settle_all([mr.open_container(db, "u", "uc") for _ in range(20)])
        assert len(ok(results)) == 1, results
        assert (await user(db, "u"))["resources"]["energy"] == 5

    rs(run)


@pytest.mark.tz("H5")
def test_h5_device_cluster_shares_daily_chest_budget(monkeypatch):
    import minigame_rewards as mr
    from core import warehouse

    async def run(db):
        monkeypatch.setattr(warehouse, "user_warehouse", AsyncMock(return_value={"free": 10 ** 6}))
        await db.users.insert_many([{"id": "u1", "resources": {}}, {"id": "u2", "resources": {}}])
        await db.fingerprints.insert_many([{"user_id": "u1", "visitor_id": "same-phone"},
                                           {"user_id": "u2", "visitor_id": "same-phone"}])
        await db.mg_containers.insert_one({"id": "c", "is_active": True, "rolls": 1,
                                           "rows": [{"kind": "resource", "resource": "energy", "weight": 1,
                                                     "min": 5, "max": 5}]})
        cfg = {"chests_per_day": 1, "chest_container_id": "c", "chest_min_stars": 2}
        first = await mr.game_chest(db, "u1", "s1", 3, cfg, notify=None)
        second = await mr.game_chest(db, "u2", "s2", 3, cfg, notify=None)
        assert first["given"]
        # аккаунты одного устройства — один риск-кластер: суточный лимит не обходится вторым аккаунтом
        assert not second["given"], second

    rs(run)


# ═════════════════════════════════ H6 ═════════════════════════════════
async def _mm(db, monkeypatch, treasury_micro, **cfg):
    # Owner's rule (20 Dec 2026): the City Market pays bonus only; its budget is bonus_daily_cap_city and the
    # per-player (device group) cap is per_newbie_daily_cap_city. The treasury must never be touched.
    import market_maker as mm
    s = await trade_server(db, monkeypatch)
    await fund(db, "treasury:city", treasury_micro)
    await mm.save_config(db, {"newbie_buy_enabled": True, "buy_discount_pct": 0,
                              "bonus_daily_cap_city": 10_000, "per_newbie_daily_cap_city": 100_000,
                              "player_daily_cap_units": 100000, "max_player_share_pct": 100, **cfg})
    await db.mm_daily.insert_one({"day": mm._day()})
    return s, mm


async def _sellers(db, ids):
    await db.users.insert_many([{"id": u, "balance_ton": 0.0, "bonus_balance": 0.0} for u in ids])
    await db.businesses.insert_many([{"id": "b-" + u, "level": 1, "owner": u, "business_type": "helios"}
                                     for u in ids])


@pytest.mark.tz("H6")
@pytest.mark.parametrize("limits", [False, True])
def test_h6_treasury_never_negative_with_any_flags(monkeypatch, limits):
    async def run(db):
        s, mm = await _mm(db, monkeypatch, 50_000, player_limits_enabled=limits,
                          bonus_daily_cap_city=50)                          # бюджет 0,05 GRAM бонусом
        ids = [f"s{i}" for i in range(20)]
        await _sellers(db, ids)
        await db.market_listings.insert_many([listing("L" + u, seller=u) for u in ids])   # по 0,03 GRAM
        await settle_all([mm.run_buy_side(db, s._admin_buyout_apply_sale, only_listing="L" + u) for u in ids])
        assert await account(db, "treasury:city") == 50_000              # казна не тратится вовсе
        trades = await db.mm_trades.find({}).to_list(None)
        assert trades and all(t["payout"] == "bonus" for t in trades)
        bought = sum(t["total_ton"] for t in trades)
        assert bought <= 0.05 + 1e-9                                     # бюджет не превышен параллельно
        assert await cash(db, ids) == 0                                  # real продавцам не платится
        bonus = sum(u["bonus_balance"] for u in await db.users.find({"id": {"$in": ids}}).to_list(None))
        assert bonus <= bought + 1e-9
        await assert_no_negatives(db)

    rs(run)


@pytest.mark.tz("H6")
def test_h6_parallel_lots_do_not_bypass_per_user_and_device_cap(monkeypatch):
    async def run(db):
        s, mm = await _mm(db, monkeypatch, 10_000_000, player_limits_enabled=False, per_newbie_daily_cap_city=60)
        await _sellers(db, ["a", "b"])
        await db.fingerprints.insert_many([{"user_id": "a", "visitor_id": "dev"}, {"user_id": "b", "visitor_id": "dev"}])
        lots = [listing(f"L{i}", seller="a" if i % 2 else "b") for i in range(20)]
        await db.market_listings.insert_many(lots)
        await settle_all([mm.run_buy_side(db, s._admin_buyout_apply_sale, only_listing=l["id"]) for l in lots])
        bought = sum(t["total_ton"] for t in await db.mm_trades.find({}).to_list(None))
        assert bought <= 0.06 + 1e-9, bought                    # одно устройство = один игрок
        assert await account(db, "treasury:city") == 10_000_000

    rs(run)


@pytest.mark.tz("H6")
def test_h6_bonus_purchase_round_trip_creates_no_real(monkeypatch):
    async def run(db):
        s, mm = await _mm(db, monkeypatch, 1_000_000, player_limits_enabled=False)
        await _sellers(db, ["s"])
        await db.users.insert_one({"id": "a", "balance_ton": 0.0, "bonus_balance": 1.0, "resources": {}})
        await db.businesses.insert_one({"id": "b-a", "level": 1, "owner": "a", "business_type": "helios"})
        await db.market_listings.insert_one(listing("L", seller="s"))
        await s.buy_from_market(s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="buy"),
                                SimpleNamespace(id="a", wallet_address=None))
        a = await user(db, "a")
        assert a["balance_ton"] == 0 and a["bonus_balance"] == pytest.approx(0.97)
        # тот же товар — обратно Городу
        await db.users.update_one({"id": "a"}, {"$inc": {"resources.energy": -10}})
        await db.market_listings.insert_one(listing("LA", seller="a"))
        await mm.run_buy_side(db, s._admin_buyout_apply_sale, only_listing="LA")
        a = await user(db, "a")
        assert a["balance_ton"] == 0, a                          # real из бонуса не появился
        assert await account(db, "treasury:city") == 1_000_000  # казна не платила real за бонусный товар
        trades = await db.mm_trades.find({"user_id": "a"}).to_list(None)
        assert trades and all(t["payout"] == "bonus" for t in trades)

    rs(run)


# ═════════════════════════════════ H7 ═════════════════════════════════
BORROWER = SimpleNamespace(id="a", wallet_address=None)
BANKER = SimpleNamespace(id="b", wallet_address=None)


async def _credit_seed(db, monkeypatch):
    from server_parts import server
    from core import loan_funding, wallet
    monkeypatch.setattr(server, "db", db)
    await loan_funding.indexes(db)
    for name in ("operation_receipts", "wallet_accounts", "wallet_operations", "wallet_ledger", "platform_ledger"):
        await db.create_collection(name)
    await db.users.insert_many([{"id": "a", "balance_ton": 2.0}, {"id": "b", "balance_ton": 5.0}])
    await db.businesses.insert_many([
        {"id": "biz", "owner": "a", "level": 1, "business_type": "helios"},
        {"id": "bank", "owner": "b", "level": 1, "business_type": "gram_bank", "durability": 100}])
    await db.transactions.insert_one({"id": "purchase", "type": "business_purchase", "business_id": "biz",
                                      "user_id": "a", "status": "completed", "from_real": 4, "from_bonus": 0,
                                      "created_at": wallet.utc()})
    return server, loan_funding


def _loan(s, key, lender="government", amount=1):
    return s.CreditSystemRequest(request_id=key, collateral_business_id="biz", amount=amount,
                                 salary_deduction_percent=20, lender_type=lender)


@pytest.mark.tz("H7")
def test_h7_one_collateral_one_live_loan_across_lenders(monkeypatch):
    async def run(db):
        s, loans = await _credit_seed(db, monkeypatch)
        await fund(db, loans.GOV, 5_000_000)
        await s.credit_bank_reserve("bank", s.BankReserveRequest(request_id="fund", amount=2), BANKER)
        reqs = [_loan(s, f"g{i}") for i in range(10)] + [_loan(s, f"k{i}", "bank") for i in range(10)]
        results = await settle_all([s.apply_for_credit(r, BORROWER) for r in reqs])
        assert len(ok(results)) == 1, results
        assert await db.credits.count_documents({"collateral_business_id": "biz", "status": {"$in": ["active", "overdue"]}}) == 1
        assert (await user(db, "a"))["balance_ton"] == pytest.approx(3.0)       # получен ровно один кредит
        # уникальный частичный индекс на живой залог
        from pymongo.errors import DuplicateKeyError
        with pytest.raises(DuplicateKeyError):
            await db.credits.insert_one({"id": "x", "collateral_business_id": "biz", "status": "overdue"})

    rs(run)


@pytest.mark.tz("H7")
def test_h7_player_bank_principal_never_from_platform(monkeypatch):
    async def run(db):
        s, loans = await _credit_seed(db, monkeypatch)
        await fund(db, loans.GOV, 5_000_000)
        with pytest.raises(HTTPException):                        # пустой резерв банка — кредита нет
            await s.apply_for_credit(_loan(s, "empty", "bank"), BORROWER)
        assert await loans.available(db, loans.GOV) == 5
        await s.credit_bank_reserve("bank", s.BankReserveRequest(request_id="fund", amount=1), BANKER)
        assert (await user(db, "b"))["balance_ton"] == pytest.approx(4.0)       # тело — из денег кредитора
        row = await s.apply_for_credit(_loan(s, "bank-loan", "bank"), BORROWER)
        assert await loans.available(db, loans.GOV) == 5                        # казна платформы не тронута
        await s.repay_credit(row["credit_id"], "all", 0, BORROWER)
        credit = await db.credits.find_one({"id": row["credit_id"]})
        assert credit["status"] in ("paid", "repaid", "closed", "completed"), credit["status"]
        pool = loans.bank_pool("bank", "b")
        assert await loans.available(db, pool) == 1                             # тело вернулось источнику
        interest = credit["total_debt"] - credit["amount"]
        assert (await user(db, "b"))["balance_ton"] == pytest.approx(4.0 + interest)   # проценты — кредитору
        assert await loans.available(db, loans.GOV) == 5

    rs(run)


@pytest.mark.tz("H7")
def test_h7_micro_payment_does_not_cure_overdue(monkeypatch):
    async def run(db):
        s, loans = await _credit_seed(db, monkeypatch)
        await fund(db, loans.GOV, 5_000_000)
        cid = (await s.apply_for_credit(_loan(s, "issue"), BORROWER))["credit_id"]
        await db.credits.update_one({"id": cid}, {"$set": {"status": "overdue", "is_doubled_rate": True,
                                                            "overdue_since": datetime.now(timezone.utc).isoformat()}})
        await settle_all([s.repay_credit(cid, f"tiny{i}", 0.001, BORROWER) for i in range(5)])
        row = await db.credits.find_one({"id": cid})
        assert row["status"] == "overdue", row["status"]
        assert row["paid"] <= 0.005 + 1e-9

    rs(run)


@pytest.mark.tz("H7")
def test_h7_501st_credit_processed_and_cron_replay_does_not_duplicate(monkeypatch):
    import background_tasks as jobs
    from core import wallet

    async def run(db):
        monkeypatch.setattr(jobs, "_get_shared_db", lambda: db)
        await db.users.insert_one({"id": "last", "balance_ton": 5.0, "total_income": 2})
        await db.credits.insert_many([{"id": f"c{i}", "status": "active", "remaining": 2, "borrower_id": "nobody"}
                                      for i in range(500)])
        await db.credits.insert_one({"id": "501", "status": "active", "remaining": 2, "borrower_id": "last",
                                     "salary_deduction_percent": .25, "created_at": wallet.utc()})
        await asyncio.gather(jobs.process_credits(), jobs.process_credits())   # два воркера одновременно
        await jobs.process_credits()                                           # и повтор cron
        assert await db.transactions.count_documents({"credit_id": "501"}) == 1
        assert (await user(db, "last"))["balance_ton"] == pytest.approx(4.5)
        assert (await db.credits.find_one({"id": "501"}))["remaining"] == pytest.approx(1.5)

    rs(run)


# ═════════════════════════════════ H8 ═════════════════════════════════
async def _partner_seed(db, programs=("pr",)):
    from core.partner_returns import indexes
    await indexes(db)
    await db.users.insert_many([{"id": "u", "referrerId": "p"}, {"id": "p", "balance_ton": 0.0}])
    await db.qualified_referrals.insert_one({"_id": "receipt", "type": "qualified_referral", "partner": True,
                                             "user_id": "u", "referrer_id": "p", "real": 2})
    await db.transactions.insert_one({"id": "receipt", "user_id": "u", "status": "completed",
                                      "qualification_state": "qualified"})
    out = []
    for pid in programs:
        prog = {"id": pid, "referrer_user_id": "p", "per_active_user_city": 250}
        await db.partner_programs.insert_one(dict(prog))
        await fund(db, "pool:partner-" + pid, 1_000_000)
        out.append(prog)
    return out


@pytest.mark.tz("H8")
def test_h8_parallel_activation_pays_once_and_cabinet_equals_ledger():
    from routes.partner_programs import activate_partner

    async def run(db):
        (prog,) = await _partner_seed(db)
        results = await settle_all([activate_partner(db, prog, "u") for _ in range(20)])
        assert not errors(results), errors(results)[:2]
        assert sum(r.get("credited", 0) for r in results) == 250
        p = await user(db, "p")
        ledger = [r for r in await db.platform_ledger.find({"kind": "partner_commission"}).to_list(None)]
        assert len(ledger) == 1
        assert p["balance_ton"] == pytest.approx(0.25) == pytest.approx(sum(r["ton"] for r in ledger))
        assert p["b2b_earned_city"] == pytest.approx(250)
        assert (await db.partner_programs.find_one({"id": "pr"}))["paid_city_total"] == pytest.approx(250)
        assert await db.transactions.count_documents({"type": "partner_commission"}) == 1
        assert await account(db, "pool:partner-pr") == 750_000
        assert await db.partner_program_progress.count_documents({"activated": True}) == 1

    rs(run)


@pytest.mark.tz("H8")
def test_h8_separate_programs_counted_separately_and_unfunded_pays_nothing():
    from routes.partner_programs import activate_partner

    async def run(db):
        progs = await _partner_seed(db, ("pr1", "pr2"))
        await db.partner_programs.insert_one({"id": "empty", "referrer_user_id": "p", "per_active_user_city": 250})
        await settle_all([activate_partner(db, pr, "u") for pr in progs for _ in range(10)])
        empty = await settle_all([activate_partner(db, {"id": "empty", "referrer_user_id": "p",
                                                        "per_active_user_city": 250}, "u")])
        rows = await db.partner_program_progress.find({"activated": True}).to_list(None)
        # один квалифицирующий чек даёт одну выплату на программу и не больше
        assert rows and len(rows) == len({r["program_id"] for r in rows})
        assert await db.platform_ledger.count_documents({"kind": "partner_commission"}) == len(rows)
        assert "empty" not in {r["program_id"] for r in rows}
        assert await account(db, "pool:partner-empty") == 0
        p = await user(db, "p")
        ledger_total = sum(r["ton"] for r in await db.platform_ledger.find({"kind": "partner_commission"}).to_list(None))
        assert p["balance_ton"] == pytest.approx(ledger_total)
        assert p.get("b2b_earned_city", 0) == pytest.approx(ledger_total * 1000)
        assert not ok(empty) or not ok(empty)[0].get("credited")

    rs(run)


# ═══════════════════════ H9–H12, H14: рецепты и симуляция ═══════════════════════
def sim(name):
    path = SIM / name
    assert path.exists(), f"нет файла симуляции {path}"
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def map_slots():
    """Число участков каждого типа на реальной карте (backend/data/city_layout_v1.json)."""
    layout = json.loads((BACKEND / "data" / "city_layout_v1.json").read_text(encoding="utf-8"))
    counts = {}
    for slot in layout["slots"]:
        counts[slot["business_type"]] = counts.get(slot["business_type"], 0) + 1
    return counts


@pytest.mark.tz("H9")
def test_h9_profit_ton_has_working_consumer_on_every_level():
    import business_config as bc
    consumers = [b for b, cfg in bc.BUSINESS_LEVELS.items()
                 if all("profit_ton" in (cfg["consumption"].get(lvl) or {}) for lvl in range(1, 11))]
    assert consumers, "profit_ton (Кибер-фуд) никто не потребляет"
    slots = map_slots()
    assert any(slots.get(b, 0) for b in consumers), "потребители profit_ton отсутствуют на карте"
    for b in consumers:
        for lvl in range(1, 11):
            assert bc.get_consumption_breakdown(b, lvl).get("profit_ton", 0) > 0, (b, lvl)


@pytest.mark.tz("H9")
def test_h9_cyber_cafe_simulated_for_every_level_and_demand_profile():
    rows = [r for r in sim("levels.csv") if r["type"] == "cyber_cafe"]
    seen = {(r["demand"], int(r["level"])) for r in rows}
    assert seen == {(d, lvl) for d in ("low", "base", "high") for lvl in range(1, 11)}, sorted(seen)


@pytest.mark.tz("H9")
def test_h9_no_unfunded_city_buyback_of_profit_ton():
    import market_maker as mm
    # Город покупает только перечисленные ресурсы и только за счёт кошелька treasury:city (H6).
    assert "profit_ton" not in mm.DEFAULT_CONFIG["buy_resources"]


@pytest.mark.tz("H9")
def test_h9_cyber_cafe_not_loss_making_under_base_demand():
    """Суть дефекта H9: cyber_cafe убыточен. По симуляции Codex — чистый результат кафе, базовый спрос."""
    rows = [r for r in sim("levels.csv") if r["type"] == "cyber_cafe" and r["demand"] == "base"]
    losing = {int(r["level"]): float(r["net_real_day"]) for r in rows if float(r["net_real_day"]) < 0}
    assert not losing, f"cyber_cafe убыточен на уровнях (GRAM/сутки): {losing}"


@pytest.mark.tz("H10")
def test_h10_t3_output_strictly_grows_with_level():
    import business_config as bc
    flat = {}
    for b in T3:
        prod = bc.BUSINESS_LEVELS[b]["production"]
        bad = [lvl for lvl in range(2, 11) if prod[lvl] <= prod[lvl - 1]]
        if bad:
            flat[b] = {lvl: (prod[lvl - 1], prod[lvl]) for lvl in bad}
    assert not flat, f"немонотонный выпуск T3: {flat}"


@pytest.mark.tz("H10")
def test_h10_every_t3_upgrade_adds_value_in_simulation():
    rows = [r for r in sim("paired.csv") if r["tier"] == "3" and r["demand"] == "base" and int(r["level"]) > 1]
    assert len(rows) == 7 * 9
    non_growing = sorted((r["type"], int(r["level"])) for r in rows if r["non_growing"] == "1")
    assert not non_growing, f"улучшения T3 без прироста: {non_growing}"


@pytest.mark.tz("H10")
def test_h10_t3_upgrade_payback_within_product_range():
    """ТЗ: payback шага в продуктовом диапазоне (пример ТЗ — 60–120 дней)."""
    rows = [r for r in sim("paired.csv") if r["tier"] == "3" and r["demand"] == "base" and int(r["level"]) > 1]
    slow = {}
    for r in rows:
        days = float(r["marginal_real_days"]) if r["marginal_real_days"] else float("inf")
        if days > 120:
            slow[(r["type"], int(r["level"]))] = round(days, 1)
    assert not slow, f"{len(slow)} из {len(rows)} шагов T3 окупаются дольше 120 дней: {dict(list(slow.items())[:8])}"


def _vr_ratio(level, activity=1.0):
    import business_config as bc
    slots = map_slots()
    supply = demand = 0.0
    for b, cfg in bc.BUSINESS_LEVELS.items():
        n = slots.get(b, 0) * activity
        if bc.BUSINESSES.get(b, {}).get("produces") == "vr_experience":
            supply += cfg["production"][level] * n
        demand += (cfg["consumption"].get(level) or {}).get("vr_experience", 0) * n
    return supply / demand


@pytest.mark.tz("H11")
def test_h11_vr_supply_demand_in_target_corridor_on_real_map():
    ratios = {lvl: round(_vr_ratio(lvl), 3) for lvl in (1, 5, 10)}
    assert all(0.95 <= r <= 1.10 for r in ratios.values()), f"VR предложение/спрос по карте: {ratios}"


@pytest.mark.tz("H11")
def test_h11_vr_simulated_for_levels_and_activity_shares_and_matches_config():
    rows = [r for r in sim("vr.csv") if r["case"].startswith("vr_original_")]
    assert {(int(r["level"]), int(r["activity_pct"])) for r in rows} == \
        {(lvl, a) for lvl in (1, 5, 10) for a in (50, 80, 100)}
    for r in rows:   # «original» в CSV — это текущая конфигурация кода
        assert float(r["table_ratio"]) == pytest.approx(_vr_ratio(int(r["level"])), rel=1e-3)
    off = {(int(r["level"]), int(r["activity_pct"])): float(r["run_ratio"]) for r in rows
           if not 0.95 <= float(r["run_ratio"]) <= 1.10}
    assert not off, f"фактическое предложение/спрос VR вне 0,95–1,10: {off}"


@pytest.mark.tz("H12")
def test_h12_t3_upgrade_materials_reduced_below_audited_level():
    """ТЗ H12: до L10 требовалось 1 411–1 486 ед. T3; costs нужно пересчитать (ориентир аудита — qty/10)."""
    import business_config as bc
    t3_materials = {bc.BUSINESSES[b]["produces"] for b in T3}
    totals = {}
    for b, steps in bc.UPGRADE_COSTS_TABLE.items():
        res = {s.get("resource") for s in steps.values()}
        if res & t3_materials:
            totals[b] = sum(s.get("qty", 0) for s in steps.values())
    heavy = {b: q for b, q in totals.items() if bc.BUSINESSES[b]["tier"] == 3 and q >= 1411}
    assert not heavy, f"T3-материалы до L10 не пересчитаны: {heavy}"


@pytest.mark.tz("H14")
def test_h14_engaged_players_grow_from_10k_to_50k_on_current_map():
    rows = {(int(r["players"]), int(r["request_pct"])): r for r in sim("capacity.csv")}
    served_10k = int(rows[(10000, 100)]["fixed_served"])
    served_50k = int(rows[(50000, 100)]["fixed_served"])
    # fixed_* — текущий код (карта без расширения); expanded_* — гипотеза, которой в коде нет
    assert served_50k > served_10k, f"текущая карта обслуживает {served_10k} и {served_50k} владельцев"


@pytest.mark.tz("H14")
def test_h14_three_business_limit_enforced(monkeypatch):
    from core.helpers import check_business_purchase_limits

    async def run(db):
        await db.users.insert_one({"id": "u"})
        await db.businesses.insert_many([{"id": f"b{i}", "owner": "u", "level": 1, "business_type": "helios"}
                                         for i in range(3)])
        allowed, err = await check_business_purchase_limits(db, {"id": "u"}, {"u"}, "helios")
        assert not allowed and err

    rs(run)


# ═════════════════════════════════ H13 ═════════════════════════════════
async def _report(db, monkeypatch, onchain=None):
    import reconciliation
    monkeypatch.setattr(reconciliation, "project_wallets", AsyncMock(return_value=["EQ-project"] if onchain is not None else []))
    monkeypatch.setattr(reconciliation, "onchain_balance", AsyncMock(return_value=onchain))
    return reconciliation


@pytest.mark.tz("H13")
def test_h13_each_liability_type_lands_in_its_row(monkeypatch):
    async def run(db):
        rec = await _report(db, monkeypatch)
        await db.users.insert_one({"id": "x", "balance_ton": 2.0, "bonus_balance": 3.0, "frozen_ton": 0.5,
                                   "frozen_city_for_tenders": 700})
        await db.transactions.insert_many([
            {"id": "w", "tx_type": "withdrawal", "status": "pending", "amount_ton": 1.5},
            {"id": "r", "tx_type": "refund", "status": "pending", "amount_ton": 0.3},
            {"id": "q", "qualification_state": "hold", "qualification_bonus": 1.5}])
        await db.market_orders.insert_one({"status": "active", "escrow_ton": 0.4, "escrow_bonus_ton": 0.1})
        await db.wallet_reserves.insert_one({"asset": "real", "status": "reserved", "remaining_micro": 250_000})
        await fund(db, "pool:bank-1-b", 600_000)
        await fund(db, "treasury:city", 1_000_000)
        await db.credits.insert_one({"status": "active", "remaining": 1.15})
        await db.founder_pass_holdings.insert_one({"status": "active", "max_payout": 3, "paid_total": 1})
        await db.b2b_partners.insert_one({"earn_total": 0.7, "paid_total": 0.2})
        await db.seasons.insert_one({"status": "published", "payout_snapshot": {"total_prize_ton": 4}})
        await db.promo_campaigns.insert_one({"type": "referral_rally", "status": "active",
                                             "config": {"prizes_ton": [1, 2]}})
        rep = await rec.report(db)
        cash_, game = rep["cash"], rep["game"]
        expect_cash = {"pending_withdrawals": 1.5, "spot_real": 0.3, "spot_bonus": 0.1, "rental_escrow": 0.5,
                       "tender_in_wallets": 0.7, "wallet_reserves": 0.25, "bank_reserves": 0.6, "treasury": 1.0,
                       "real_wallets": 2.0}
        expect_game = {"loan_receivables": 1.15, "founder_ceiling": 2, "b2b_outstanding": 0.5, "refunds_due": 0.3,
                       "season_pool": 4, "rally_prizes": 3, "activation_ceiling": 1.5, "bonus_face": 3.1}
        assert {k: round(cash_[k], 6) for k in expect_cash} == expect_cash
        assert {k: round(game[k], 6) for k in expect_game} == expect_game
        assert cash_["claims"] == pytest.approx(0.6 + 2 + 1.5 + 0.5 + 0.3 + 0.25 + 0.3 + 0.5)

    rs(run)


@pytest.mark.tz("H13")
def test_h13_alliance_treasury_counted_as_liability(monkeypatch):
    """Взносы в казну альянса (real+bonus) выплачиваются игрокам бонусом — это обязательство перед игроками."""
    async def run(db):
        rec = await _report(db, monkeypatch)
        await db.users.insert_one({"id": "x", "balance_ton": 1.0, "bonus_balance": 0.0})
        base = await rec.report(db)
        await db.alliances.insert_one({"id": "a", "treasury_city": 5000.0})     # 5 GRAM в казне альянса
        rep = await rec.report(db)
        grew = rep["game"]["stress_ceiling"] - base["game"]["stress_ceiling"] + \
            rep["cash"]["claims"] - base["cash"]["claims"]
        assert grew == pytest.approx(5.0), "казна альянса не попала ни в одну строку отчёта"

    rs(run)


@pytest.mark.tz("H13")
def test_h13_real_difference_over_one_gram_opens_incident(monkeypatch):
    async def run(db):
        await db.cash_opening.insert_one({"_id": "reconciled", "assets": 10.0, "deposits": 0, "withdrawals": 0})
        rec = await _report(db, monkeypatch, onchain=11.0)
        await rec.daily_check(db)
        assert not await db.reconciliation_incidents.count_documents({})
        await _report(db, monkeypatch, onchain=11.01)
        await rec.daily_check(db)
        assert await db.reconciliation_incidents.count_documents({"status": "open"}) == 1
        await _report(db, monkeypatch, onchain=8.9)
        await rec.daily_check(db)
        assert await db.reconciliation_runs.count_documents({}) == 3

    rs(run)


# ═════════════════════════════════ H15 ═════════════════════════════════
class _Spy:
    """Перехват pipeline, который leaderboard отправляет в users.aggregate."""
    def __init__(self, db):
        self._db, self.pipelines = db, []

    def __getattr__(self, name):
        coll = getattr(self._db, name)
        if name != "users":
            return coll
        spy = self

        class Users:
            def __getattr__(self, attr):
                return getattr(coll, attr)

            def aggregate(self, pipeline, *a, **k):
                spy.pipelines.append(pipeline)
                return coll.aggregate(pipeline, *a, **k)
        return Users()


@pytest.mark.tz("H15")
def test_h15_leaderboard_query_is_bounded_and_indexed():
    import promo_service as ps
    from core import referral_qualification as rq

    async def run(db):
        n = 500
        await rq.indexes(db)
        await db.users.insert_many([{"id": f"u{i}", "referrerId": f"u{i // 10}"} for i in range(n)])
        spy = _Spy(db)
        rows, total = await ps.compute_referrals_leaderboard(spy, include_partners=True, campaign_id="_global_",
                                                             limit=10)
        assert total == n and rows[0]["total"] == 10
        ex = await db.command({"explain": {"aggregate": "users", "pipeline": spy.pipelines[0], "cursor": {}},
                               "verbosity": "executionStats"})
        examined = scans = 0
        for st in ex.get("stages", []):
            if "$cursor" in st:
                examined += st["$cursor"]["executionStats"]["totalDocsExamined"]
            examined += st.get("totalDocsExamined", 0)      # статистика $lookup лежит рядом со спецификацией
            scans += st.get("collectionScans", 0)
        # O(N), а не O(N²): на 500 пользователей не больше нескольких проходов, без скана на каждого
        assert examined <= 5 * n and scans <= 1, f"docsExamined={examined}, collectionScans={scans}"

    rs(run)


@pytest.mark.tz("H15")
def test_h15_repeated_referral_event_counted_once():
    import promo_service as ps

    async def run(db):
        await db.users.insert_many([{"id": "r"}, {"id": "u", "referrerId": "r"}])
        event = {"type": "qualified_referral", "user_id": "u", "referrer_id": "r", "campaign_id": None, "partner": False}
        await db.qualified_referrals.insert_many([{"_id": "e1", **event}, {"_id": "e2", **event}])
        rows, _ = await ps.compute_referrals_leaderboard(db, include_partners=False, campaign_id="_global_")
        me = next(r for r in rows if r["user_id"] == "r")
        assert me["active"] == 1 and me["total"] == 1

    rs(run)
