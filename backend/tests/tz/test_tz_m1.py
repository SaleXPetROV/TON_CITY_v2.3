"""Приёмка по ТЗ, средние пункты M1–M10 (часть 1).

Каждый тест проверяет раздел «Тесты и приёмка» своего пункта и строки матрицы 8.2.
Транзакции и гонки — на одноразовой базе replica set (tzkit.rs).
Внешние сервисы (Telegram, Toncenter, уведомления) подменены.
"""
import asyncio
import csv
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from core.db_indexes import ensure_tick
import pytest
from fastapi import HTTPException

from tzkit import assert_no_negatives, rs

ROOT = Path(__file__).resolve().parents[3]
SIM = ROOT / "docs" / "economy_rework" / "simulation"


# ───────────────────────── общие помощники ─────────────────────────

def lot(key="L", seller="s", amount=10, price=0.003, business="s"):
    return {"id": key, "status": "active", "resource_type": "energy", "seller_id": seller,
            "price_per_unit": price, "amount": amount, "business_id": business,
            "created_at": "2026-12-17T00:00:00+00:00"}


async def pool(db, name="treasury:city", units=10**9, asset="real"):
    from core import wallet
    await db.wallet_accounts.insert_one({"_id": wallet.key("account", name, asset),
                                         "account": name, "asset": asset, "available": units})


async def server_on(db, monkeypatch):
    """server.py на одноразовой базе; уведомления и квесты подменены."""
    from server_parts import server
    import core.notify
    import core.sale_notify
    await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    monkeypatch.setattr(core.notify, "notify_user", AsyncMock())
    monkeypatch.setattr(server, "_get_buyer_free_warehouse", AsyncMock(return_value=10**6))
    return server


async def market(db, monkeypatch, buyer_real, buyer_bonus):
    """Продавец s (бизнес L1, реферер r) и покупатель a; лот 10 energy по 0.003."""
    s = await server_on(db, monkeypatch)
    await db.users.insert_many([
        {"id": "s", "balance_ton": 0, "bonus_balance": 0, "referrerId": "r"},
        {"id": "a", "balance_ton": buyer_real, "bonus_balance": buyer_bonus},
        {"id": "r", "balance_ton": 0, "bonus_balance": 0},
    ])
    await db.businesses.insert_many([{"id": u, "level": 1, "owner": u, "business_type": "helios"} for u in "as"])
    await db.market_listings.insert_one(lot())
    return s


# ───────────────────────── M1 ─────────────────────────

@pytest.mark.tz("M1")
def test_m1_city_buyback_pays_no_referral(monkeypatch):
    """City buyback (админ-выкуп и Городской рынок) не создаёт реферальной выплаты."""
    import market_maker as mm

    async def go(db):
        s = await market(db, monkeypatch, 10, 0)
        await pool(db)
        admin = SimpleNamespace(id="admin", username="adm")
        req = s.AdminBuyoutExecute(items=[{"listing_id": "L", "amount": 5}], request_id="buy1")
        await s.admin_buyout_execute(req, admin)
        seller = await db.users.find_one({"id": "s"})
        # правило владельца: Город платит за товар только бонусом
        assert seller["bonus_balance"] > 0 and seller["balance_ton"] == 0, seller
        # Городской рынок (market maker) — второй канал выкупа Городом
        await mm.save_config(db, {"player_limits_enabled": False, "buy_discount_pct": 0})
        await db.market_listings.insert_one(lot("L2"))
        await mm.run_buy_side(db, s._admin_buyout_apply_sale, only_listing="L2")
        assert await db.mm_trades.count_documents({}) >= 1
        ref = await db.users.find_one({"id": "r"})
        assert ref["balance_ton"] == 0 and ref["bonus_balance"] == 0
        assert not ref.get("totalEarnedFromReferrals") and not ref.get("totalReferralBonusEarned")
        assert await db.transactions.count_documents({"tx_type": "referral_income"}) == 0
        assert await assert_no_negatives(db) is None
    rs(go)


@pytest.mark.tz("M1")
@pytest.mark.parametrize("real,bonus", [(0, 1.0), (10, 0.018), (10, 0)], ids=["bonus100", "mix40_60", "real100"])
def test_m1_p2p_referral_only_from_real_part_within_rate_and_tax(monkeypatch, real, bonus):
    """P2P на 100% bonus не создаёт real-комиссии; с real — не больше ставки от real-части и не больше налога."""
    async def go(db):
        s = await market(db, monkeypatch, real, bonus)
        req = s.BuyFromMarketRequest(listing_id="L", amount=10, request_id="p2p1")
        res = await s.buy_from_market(req, SimpleNamespace(id="a", wallet_address=None))
        paid_real, paid_bonus = res["paid_from_real"], res["paid_from_bonus"]
        assert paid_real + paid_bonus == pytest.approx(0.03)
        ref = await db.users.find_one({"id": "r"})
        commission = (ref.get("balance_ton") or 0) + (ref.get("bonus_balance") or 0)
        tax_doc = await db.platform_ledger.find_one({"kind": "market_tax"})
        receipt = await db.transactions.find_one({"tx_type": "market_purchase"})
        if not paid_real:
            assert commission == 0, "100% bonus не должен давать реферальную выплату"
            assert await db.transactions.count_documents({"tx_type": "referral_income"}) == 0
        else:
            assert commission > 0
            assert commission <= 0.05 * paid_real + 1e-9, "база — только real-часть"
            assert commission <= receipt["tax_real"] + 1e-9, "не больше собранного real-налога (funded cap)"
            assert ref.get("bonus_balance", 0) == 0, "real-комиссия продавца L1 не уходит в bonus"
            bd = tax_doc["breakdown"]
            assert bd["gross"] == pytest.approx(0.03)
            assert bd["funded_real"] == pytest.approx(paid_real)
            assert bd["commission"] == pytest.approx(commission)
        # сохранение real: покупатель заплатил = продавец + реферер + казна
        seller = await db.users.find_one({"id": "s"})
        real_out = seller["balance_ton"] + (ref.get("balance_ton") or 0) + (tax_doc or {}).get("real_ton", 0)
        assert real_out == pytest.approx(paid_real, abs=2e-6)
        assert await assert_no_negatives(db) is None
    rs(go)


# ───────────────────────── M2 ─────────────────────────

def _chain():
    from tonsdk.utils import Address
    recv = Address("0:" + "11" * 32).to_string(is_user_friendly=False)
    sender = Address("0:" + "22" * 32).to_string(is_user_friendly=False)
    return recv, sender


def _deposit_fixture(nano=1_500_000_000, utime=1_766_000_000, h="ab" * 32, network="testnet"):
    recv, sender = _chain()
    settings = {"type": "ton_wallet", "network": network, "receiver_address": recv, "min_confirmations": 2}
    candidate = {"hash": h, "sender": sender, "amount": nano, "utime": utime}
    tx = {"hash": h, "emulated": False, "description": {"aborted": False}, "account": recv, "now": utime,
          "mc_block_seqno": 100, "in_msg": {"bounced": False, "destination": recv, "source": sender,
                                            "value": str(nano)}}
    return settings, candidate, tx


async def _deposit_user(db, monkeypatch, tx):
    from core import deposits
    import core.notify
    _, sender = _chain()
    await db.users.insert_one({"id": "u", "raw_address": sender, "wallet_address": sender, "balance_ton": 0})
    monkeypatch.setattr(deposits, "evidence", AsyncMock(return_value=(tx, 105)))
    monkeypatch.setattr(core.notify, "notify_user", AsyncMock())


@pytest.mark.tz("M2")
def test_m2_repeated_webhook_and_reconciliation_credit_once(monkeypatch):
    """20 одновременных повторов webhook/poll одного события зачисляют депозит один раз."""
    from payment_monitor import TONPaymentMonitor
    from core import deposits

    async def go(db):
        settings, candidate, tx = _deposit_fixture()
        await _deposit_user(db, monkeypatch, tx)
        await db.game_settings.insert_one(dict(settings))
        monitor = TONPaymentMonitor(db)
        monkeypatch.setattr(monitor, "distribute_deposit_to_wallets", AsyncMock())
        results = await asyncio.gather(*(monitor.process_incoming_payment(dict(candidate), settings)
                                         for _ in range(20)), return_exceptions=True)
        assert sum(r is True for r in results) == 1, results
        # повторная сверка/повторный credit того же события
        event = await db.chain_events.find_one({})
        again = await asyncio.gather(*(deposits.credit(db, event["_id"]) for _ in range(20)),
                                     return_exceptions=True)
        assert all(r is None or isinstance(r, Exception) for r in again)
        user = await db.users.find_one({"id": "u"})
        assert user["balance_ton"] == pytest.approx(1.5)
        assert await db.deposits.count_documents({}) == 1
        assert await db.transactions.count_documents({"tx_type": "deposit"}) == 1
        assert await db.platform_ledger.count_documents({"kind": "deposit"}) == 1
        assert (await db.chain_events.find_one({}))["state"] == "credited"
    rs(go)


@pytest.mark.tz("M2")
@pytest.mark.parametrize("field", ["network", "jetton", "amount", "recipient", "sender", "hash", "depth"])
def test_m2_chain_mismatch_is_rejected(field):
    """Несовпадение сети/контракта/суммы/адресов/хеша и недостаточная глубина отклоняются."""
    from core import deposits
    settings, candidate, tx = _deposit_fixture()
    recv, sender = _chain()
    event = {"network": "testnet", "asset": "TON", "event_index": 0, "tx_hash": deposits.canonical(tx["hash"]),
             "recipient": deposits.raw(recv), "sender": deposits.raw(sender), "nano": candidate["amount"],
             "utime": candidate["utime"]}
    assert deposits.validate(event, settings, tx, 105)["mc_block"] == 100   # эталон проходит
    head = 105
    if field == "network":
        settings = dict(settings, network="mainnet")
    elif field == "jetton":
        event = dict(event, jetton_master="0:" + "33" * 32)
    elif field == "amount":
        tx = dict(tx, in_msg=dict(tx["in_msg"], value=str(candidate["amount"] + 1)))
    elif field == "recipient":
        tx = dict(tx, account="0:" + "44" * 32, in_msg=dict(tx["in_msg"], destination="0:" + "44" * 32))
    elif field == "sender":
        tx = dict(tx, in_msg=dict(tx["in_msg"], source="0:" + "55" * 32))
    elif field == "hash":
        tx = dict(tx, hash="cd" * 32)
    elif field == "depth":
        head = 100
    with pytest.raises(HTTPException):
        deposits.validate(event, settings, tx, head)


@pytest.mark.tz("M2")
def test_m2_manual_credit_needs_2fa_second_admin_and_never_doubles(monkeypatch):
    """Ручное зачисление: только finance+2FA, только подтверждённое событие, второй админ, без двойного credit."""
    monkeypatch.setenv("ADMIN_TWO_PERSON", "1")
    import pyotp
    from security import totp_crypto
    from core import adjustments, deposits

    async def go(db):
        s = await server_on(db, monkeypatch)
        settings, candidate, tx = _deposit_fixture()
        await _deposit_user(db, monkeypatch, tx)
        await db.game_settings.insert_one(dict(settings))
        await db.users.insert_many([{"id": "op", "is_admin": True, "roles": ["finance"]},
                                    {"id": "ap", "is_admin": True, "roles": ["finance"]}])
        op = SimpleNamespace(id="op", email=None, is_admin=True)
        # без 2FA финансовая роль недоступна
        with pytest.raises(HTTPException):
            await s.finance_admin(op)
        secret = pyotp.random_base32()
        monkeypatch.setattr(totp_crypto, "decrypt_secret", lambda value: secret)
        await db.users.update_many({"id": {"$in": ["op", "ap"]}},
                                   {"$set": {"is_2fa_enabled": True, "two_factor_secret": "enc"}})
        for headers in ({}, {"X-Admin-TOTP": "000000"}):
            with pytest.raises(HTTPException):
                await s.get_current_admin_with_2fa(SimpleNamespace(headers=headers), op)
        assert await s.finance_admin(op) == op
        body = {"ticket": "dep-1", "reason": "provider lost webhook", "delta": 999}
        # сеть ещё не набрала подтверждений → ручной путь закрыт (сервер сам перепроверяет платёж в сети)
        await deposits.detect(db, settings, candidate, "u")
        proven = deposits.evidence

        async def too_early(network, h):
            row, _ = await proven(network, h)
            return row, int(row["mc_block_seqno"])
        monkeypatch.setattr(deposits, "evidence", too_early)
        with pytest.raises(HTTPException) as early:
            await s.admin_manual_credit_deposit(candidate["hash"], body, op)
        assert early.value.detail == "awaiting_confirmations"
        monkeypatch.setattr(deposits, "evidence", proven)
        eid = (await db.chain_events.find_one({}))["_id"]
        await deposits.confirm(db, settings, eid)
        proposal = await s.admin_manual_credit_deposit(candidate["hash"], body, op)
        assert proposal["delta"] == pytest.approx(1.5), "сумма берётся из события, не из запроса"
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "op", proposal["id"])       # тот же админ
        # 20 подтверждений вторым админом одновременно с автоматическим зачислением
        results = await asyncio.gather(deposits.credit(db, eid),
                                       *(adjustments.approve(db, "ap", proposal["id"]) for _ in range(20)),
                                       return_exceptions=True)
        assert any(r for r in results if not isinstance(r, Exception))
        user = await db.users.find_one({"id": "u"})
        assert user["balance_ton"] == pytest.approx(1.5)
        assert await db.deposits.count_documents({}) == 1
        assert await db.transactions.count_documents({"tx_type": "deposit"}) == 1
    rs(go)


# ───────────────────────── M3 ─────────────────────────

@pytest.mark.tz("M3")
def test_m3_admin_resource_endpoint_cannot_overwrite_concurrent_tick(monkeypatch):
    """POST /admin/users/{id}/resources (AdminPage.updateUserResources) не должен абсолютным $set
    затирать параллельный тик и обходить журнал/двойное подтверждение."""
    async def go(db):
        s = await server_on(db, monkeypatch)
        await db.users.insert_one({"id": "p", "resources": {"energy": 10}})
        admin = SimpleNamespace(id="adm", username="adm", email=None)
        req = s.UserResourcesUpdate(resources={"energy": 500})
        results = await asyncio.gather(
            s.update_user_resources("p", req, admin),
            db.users.update_one({"id": "p"}, {"$inc": {"resources.energy": 3}}),
            return_exceptions=True)
        user = await db.users.find_one({"id": "p"})
        rejected = isinstance(results[0], HTTPException)
        assert rejected, ("прямая правка склада админом принята без admin_adjustment: "
                          f"energy={user['resources']['energy']}")
        assert user["resources"]["energy"] == 13
    rs(go)


@pytest.mark.tz("M3")
def test_m3_adjustment_double_click_dual_approval_and_journal(monkeypatch):
    """Повторный клик даёт одну операцию; без второго админа выдачи нет; правку можно восстановить по журналу."""
    monkeypatch.setenv("ADMIN_TWO_PERSON", "1")
    from core import adjustments

    async def go(db):
        s = await server_on(db, monkeypatch)
        await db.users.insert_one({"id": "p", "balance_ton": 0, "resources": {"energy": 5}})
        with pytest.raises(HTTPException):
            await s.admin_update_player("p", {"balance_ton": 1000}, SimpleNamespace(id="x", username="x"))
        with pytest.raises(HTTPException):
            await s.admin_update_player_resources("p", None, SimpleNamespace(id="x"))
        payload = {"ticket": "T-20", "asset": "energy", "delta": 7, "reason": "support ticket 20"}
        proposals = await asyncio.gather(*(adjustments.propose(db, "op", "p", payload) for _ in range(20)))
        assert len({p["id"] for p in proposals}) == 1
        assert await db.admin_adjustments.count_documents({}) == 1
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "op", proposals[0]["id"])
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "p", proposals[0]["id"])
        await asyncio.gather(db.users.update_one({"id": "p"}, {"$inc": {"resources.energy": 2}}),
                             *(adjustments.approve(db, "ap", proposals[0]["id"]) for _ in range(20)),
                             return_exceptions=True)
        user = await db.users.find_one({"id": "p"})
        assert user["resources"]["energy"] == 14
        rows = [r async for r in db.resource_transactions.find({})]
        assert len(rows) == 1
        row = rows[0]
        for key in ("operator", "approver", "ticket", "reason", "delta", "before", "after"):
            assert row.get(key) is not None, key
        assert row["after"] - row["before"] == 7
        assert await db.admin_logs.count_documents({}) == 1
        # крупная денежная выдача: без второго админа и без фонда невозможна
        big = await adjustments.propose(db, "op", "p", {"ticket": "big", "asset": "real", "delta": 5000,
                                                         "reason": "compensation big"})
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "op", big["id"])
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "ap", big["id"])     # фонд пуст
        assert (await db.users.find_one({"id": "p"}))["balance_ton"] == 0
        # дебет ниже остатка запрещён
        neg = await adjustments.propose(db, "op", "p", {"ticket": "neg", "asset": "energy", "delta": -100,
                                                         "reason": "wrong grant fix"})
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "ap", neg["id"])
        assert await assert_no_negatives(db) is None
    rs(go)


# ───────────────────────── M4 ─────────────────────────

@pytest.mark.tz("M4")
@pytest.mark.parametrize("buyers", [20, 100])
def test_m4_city_plot_one_owner_one_debit(monkeypatch, buyers):
    """20 (ТЗ M4) и 100 (матрица 8.2) покупателей одной ячейки: один владелец, одно списание."""
    async def go(db):
        s = await server_on(db, monkeypatch)
        monkeypatch.setattr(s, "calculate_plot_price_in_city", lambda *a: 1)
        await db.cities.insert_one({"id": "c", "name": "C", "style": "x", "grid": [[1, 1]]})
        await db.plot_cells.create_index([("city", 1), ("x", 1), ("y", 1)], unique=True)
        people = [SimpleNamespace(id=f"p{i}") for i in range(buyers)]
        await db.users.insert_many([{"id": u.id, "balance_ton": 2, "bonus_balance": 0} for u in people])
        await db.users.insert_one({"id": "poor", "balance_ton": 0.5})
        # неуспешный платёж не оставляет участок занятым
        with pytest.raises(HTTPException):
            await s.buy_city_plot("c", 0, 0, SimpleNamespace(id="poor"))
        assert await db.plots.count_documents({}) == 0
        results = await asyncio.gather(*(s.buy_city_plot("c", 0, 0, u) for u in people), return_exceptions=True)
        ok = [r for r in results if isinstance(r, dict)]
        assert len(ok) == 1, [type(r).__name__ for r in results][:5]
        assert all(isinstance(r, HTTPException) for r in results if not isinstance(r, dict))
        plot = await db.plots.find_one({"city_id": "c", "x": 0, "y": 0})
        payer = await db.users.find_one({"balance_ton": 1})
        assert plot["owner"] == payer["id"]
        assert await db.users.count_documents({"balance_ton": 2}) == buyers - 1
        assert await db.platform_ledger.count_documents({"kind": "land_sale"}) == 1
        assert await db.transactions.count_documents({"type": "land_purchase"}) == 1
        assert (await db.users.find_one({"id": "poor"}))["balance_ton"] == 0.5
        assert await assert_no_negatives(db) is None
    rs(go)


# ───────────────────────── M5 ─────────────────────────

@pytest.mark.tz("M5")
def test_m5_fifty_parallel_debits_never_overdraw():
    from core.balance import debit_user_split

    async def go(db):
        await db.users.insert_one({"id": "u", "balance_ton": 1.0, "bonus_balance": 0.25})
        results = await asyncio.gather(*(debit_user_split(db, {"id": "u"}, 0.1) for _ in range(50)))
        assert sum(r["ok"] for r in results) == 12
        user = await db.users.find_one({"id": "u"})
        assert user["bonus_balance"] + user["balance_ton"] == pytest.approx(0.05, abs=2e-6)
        assert await assert_no_negatives(db) is None
    rs(go)


@pytest.mark.tz("M5")
def test_m5_t3_buff_activation_races_never_go_negative():
    """routes/buffs.activate_t3: 20 одновременных активаций при остатке 1 — одна активация, склад не ниже нуля."""
    from routes.buffs import activate_t3

    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"neuro_core": 1}, "active_resource_buffs": []})
        await db.businesses.insert_one({"id": "b", "owner": "u", "business_type": "helios", "level": 1})

        async def one():
            user = await db.users.find_one({"id": "u"}, {"_id": 0})
            return await activate_t3(db, user, "neuro_core")
        results = await asyncio.gather(*(one() for _ in range(20)), return_exceptions=True)
        user = await db.users.find_one({"id": "u"})
        assert user["resources"]["neuro_core"] >= 0, f"склад ушёл в минус: {user['resources']['neuro_core']}"
        assert sum(isinstance(r, dict) for r in results) == 1
    rs(go)


@pytest.mark.tz("M5")
def test_m5_warehouse_spoilage_race_with_sale_never_goes_negative(monkeypatch):
    """Ежедневная порча списывает $inc без guard по прочитанному снимку: параллельная продажа уводит склад в минус."""
    import warehouse_spoilage
    import core.notify
    from core import warehouse, market_commit

    async def go(db):
        monkeypatch.setattr(core.notify, "notify_user", AsyncMock())
        await db.users.insert_one({"id": "u", "resources": {"energy": 100}})
        original = warehouse.listed_used
        state = {"done": False}

        async def listed_with_concurrent_sale(store, user):
            if not state["done"]:          # игрок выставил 90 ед., пока порча считала план
                state["done"] = True
                await market_commit.list_stock(db, lot("S1", seller="u", amount=90), 50)
            return await original(store, user)
        monkeypatch.setattr(warehouse, "listed_used", listed_with_concurrent_sale)
        await warehouse_spoilage.run(db, force=True)
        user = await db.users.find_one({"id": "u"})
        assert state["done"]
        assert user["resources"]["energy"] >= 0, f"energy={user['resources']['energy']}"
    rs(go)


@pytest.mark.tz("M5")
def test_m5_legacy_negatives_land_in_readonly_report():
    from scripts.financial_preflight import findings

    async def go(db):
        await db.users.insert_many([{"id": "a", "balance_ton": -0.5, "bonus_balance": 1, "resources": {"energy": -3}},
                                    {"id": "b", "balance_ton": 2, "resources": {"energy": 4}}])
        before = [u async for u in db.users.find({})]
        rows = [r async for r in findings(db)]
        neg = {(r["collection"], r["field"]) for r in rows if r["issue"] == "negative"}
        assert ("users", "balance_ton") in neg and ("users", "resources.energy") in neg
        assert len([r for r in rows if r["issue"] == "negative"]) == 2
        assert [u async for u in db.users.find({})] == before, "отчёт не должен менять данные (не clamp)"
    rs(go)


# ───────────────────────── M6 ─────────────────────────

async def _rental(db, monkeypatch):
    import core.notify
    monkeypatch.setattr(core.notify, "notify_user", AsyncMock())
    await db.users.insert_many([{"id": "owner", "balance_ton": 0},
                                {"id": "renter", "balance_ton": 0, "frozen_ton": 4.0}])
    r = {"id": "rent", "status": "active", "days": 3, "price_per_day_ton": 1, "commission_pct": 10,
         "renter_id": "renter", "owner_id": "owner", "business_id": "biz", "released_days": 0,
         "deposit_ton": 1, "version": 0}
    await db.rentals.insert_one(dict(r))
    await db.businesses.insert_one({"id": "biz", "owner": "renter", "rental_id": "rent", "durability": 100})
    await db.operation_receipts.create_index("actor")
    return r


@pytest.mark.tz("M6")
def test_m6_parallel_finish_release_settle_once_and_retry_is_stable(monkeypatch):
    import rental

    async def go(db):
        r = await _rental(db, monkeypatch)
        first = await rental._release(db, dict(r), 1)
        assert first == pytest.approx(1)
        assert await rental._release(db, dict(r), 1) == first, "retry возвращает прежний результат"
        jobs = []
        for i in range(20):
            stale = dict(r)          # устаревшая копия: released_days=0
            jobs.append(rental._finish(db, stale, "renter_ended") if i % 2 else rental._release(db, stale, 2))
        await asyncio.gather(*jobs, return_exceptions=True)
        doc = await db.rentals.find_one({})
        assert doc["status"] == "ended"
        assert await db.transactions.count_documents({"tx_type": "rental_unfreeze"}) == 1
        charged_days = sum([t["days"] async for t in db.transactions.find({"tx_type": "rental_charge"})])
        assert charged_days == doc["released_days"] <= 3
        users = {u["id"]: u async for u in db.users.find({})}
        fee = (await db.admin_stats.find_one({}))["rental_commission"]
        assert users["renter"]["frozen_ton"] == pytest.approx(0)
        assert users["owner"]["balance_ton"] + users["renter"]["balance_ton"] + fee == pytest.approx(4)
        # завершённый договор больше не меняется
        snap_rent = await db.rentals.find_one({})
        snap_users = [u async for u in db.users.find({})]
        await asyncio.gather(rental._release(db, dict(r), 3), rental._finish(db, dict(r), "term_over"),
                             rental.settle(db, now=datetime.now(timezone.utc) + timedelta(days=10)),
                             return_exceptions=True)
        assert await db.rentals.find_one({}) == snap_rent
        assert [u async for u in db.users.find({})] == snap_users
        assert await assert_no_negatives(db) is None
    rs(go)


# ───────────────────────── M7 / M9: экономический тик ─────────────────────────

NOW = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)


def biz(bid, owner="u", elapsed=MINUTE, at=NOW, **extra):
    return {"id": bid, "business_type": "helios", "level": 1, "owner": owner, "durability": 100,
            "last_tick": (at - elapsed).isoformat(), "last_wear_update": (at - elapsed).isoformat(),
            "shift_started_at": (at - elapsed).isoformat(), "shift_ends_at": (at + timedelta(hours=5)).isoformat(),
            **extra}


def tick_env(monkeypatch, db):
    import background_tasks as bt
    from core import production_batch as batch
    monkeypatch.setattr(bt, "TELEGRAM_ENABLED", False)
    monkeypatch.setattr(batch.smart_notify, "send_bg", lambda *a, **k: None)
    monkeypatch.setattr(bt, "_get_shared_db", lambda: db)
    return bt


def helios_need_per_minute():
    from business_config import get_consumption_breakdown
    return get_consumption_breakdown("helios", 1)["biomass"] / 1440


@pytest.mark.tz("M7")
def test_m7_stock_10_two_consumers_8_and_7_never_overspend_and_replay_once(monkeypatch):
    """Запас 10, потребности 8 и 7: суммарно не больше 10; повтор тика не даёт второй выпуск; порядок воспроизводим."""
    from core import production as p

    async def scenario(db, order):
        bt = tick_env(monkeypatch, db)
        await ensure_tick(db)
        need = helios_need_per_minute()             # потребление helios L1 за минуту = «8»
        stock = round(need * 10 / 8, 6)                # запас «10»
        await db.users.insert_one({"id": "u", "resources": {"biomass": stock}})
        docs = {"b1": biz("b1"), "b2": biz("b2", elapsed=timedelta(seconds=52.5))}   # «8» и «7»
        await db.businesses.insert_many([docs[k] for k in order])
        await bt.economic_tick(now=NOW)
        user = await db.users.find_one({})
        moves = {m["business_id"]: m async for m in db.resource_transactions.find({})}
        used = sum(sum(m["inputs_micro"].values()) for m in moves.values())
        assert used <= p.available({"biomass": stock}, "biomass")
        assert p.available(user["resources"], "biomass") >= 0
        snapshot = (await db.users.find_one({}), [b async for b in db.businesses.find({}).sort("id", 1)])
        again = await bt.economic_tick(now=NOW + timedelta(seconds=30))
        assert again["status"] == "already_completed"
        assert (await db.users.find_one({}), [b async for b in db.businesses.find({}).sort("id", 1)]) == snapshot
        assert await db.resource_transactions.count_documents({}) == len(moves)
        return {k: (m["inputs_micro"], m["outputs_micro"]) for k, m in moves.items()}

    a = rs(lambda db: scenario(db, ["b1", "b2"]))
    b = rs(lambda db: scenario(db, ["b2", "b1"]))
    assert a == b, "распределение дефицита должно быть воспроизводимым"
    assert "b1" in a


@pytest.mark.tz("M7")
def test_m7_twenty_businesses_twenty_workers_one_period(monkeypatch):
    """Матрица 8.2: 20 бизнесов одного игрока за один остаток, 20 параллельных тиков одного периода."""
    from core import production as p

    async def go(db):
        bt = tick_env(monkeypatch, db)
        await ensure_tick(db)
        stock = round(helios_need_per_minute() * 3.5, 6)
        await db.users.insert_one({"id": "u", "resources": {"biomass": stock}})
        await db.businesses.insert_many([biz(f"b{i:02d}") for i in range(20)])
        results = await asyncio.gather(*(bt.economic_tick(now=NOW) for _ in range(20)), return_exceptions=True)
        assert sum(isinstance(r, dict) and r.get("status") == "completed" for r in results) == 1, results
        assert await db.production_runs.count_documents({}) == 1
        used = sum([sum(m["inputs_micro"].values()) async for m in db.resource_transactions.find({})])
        assert used <= p.available({"biomass": stock}, "biomass")
        user = await db.users.find_one({})
        assert p.available(user["resources"], "biomass") == p.available({"biomass": stock}, "biomass") - used
        assert await db.resource_transactions.count_documents({}) == 4      # 3 полных + 1 частичный
        assert await assert_no_negatives(db) is None
    rs(go)


@pytest.mark.tz("M9")
def test_m9_wear_reduction_really_changes_wear(monkeypatch):
    async def go(db):
        bt = tick_env(monkeypatch, db)
        await ensure_tick(db)
        from routes.buffs import RESOURCE_BUFFS
        spec = RESOURCE_BUFFS["war_protocol"]           # каталожный бафф «−25% к износу»
        boost = {"resource_id": "war_protocol", "effect_type": spec["effect_type"], "source": "player",
                 "effect_value": spec["effect_value"], "activated_at": (NOW - timedelta(hours=1)).isoformat(),
                 "expires_at": (NOW + timedelta(days=1)).isoformat()}
        await db.users.insert_many([{"id": "plain", "resources": {"biomass": 26}},
                                    {"id": "buffed", "resources": {"biomass": 26}, "active_resource_buffs": [boost]}])
        await db.businesses.insert_many([biz("bp", owner="plain", durability=80),
                                         biz("bb", owner="buffed", durability=80)])
        await bt.economic_tick(now=NOW)
        plain = 80 - (await db.businesses.find_one({"id": "bp"}))["durability"]
        buffed = 80 - (await db.businesses.find_one({"id": "bb"}))["durability"]
        assert plain > 0
        assert buffed == pytest.approx(plain * spec["effect_value"], rel=1e-6)
    rs(go)


def _repair_endpoint(db):
    from routes.repair import create_repair_router
    router = create_repair_router(db)
    return next(r.endpoint for r in router.routes if r.path.endswith("/repair"))


@pytest.mark.tz("M9")
def test_m9_repair_between_ticks_is_not_overwritten(monkeypatch):
    from core.models import User

    async def go(db):
        bt = tick_env(monkeypatch, db)
        await ensure_tick(db)
        await db.users.insert_one({"id": "u", "balance_ton": 5, "bonus_balance": 0, "resources": {"biomass": 26}})
        base = datetime.now(timezone.utc)      # ремонт пишет реальное время, тик идёт рядом с ним
        await db.businesses.insert_one(biz("b", durability=60, at=base))
        await bt.economic_tick(now=base)
        assert (await db.businesses.find_one({}))["durability"] < 60
        repair = _repair_endpoint(db)
        res = await repair("b", User(id="u"))
        assert res["new_durability"] == 100
        assert (await bt.apply_global_durability_wear()).get("status") == "disabled"
        assert (await db.businesses.find_one({}))["durability"] == 100
        await bt.economic_tick(now=base + 2 * MINUTE)
        after = (await db.businesses.find_one({}))["durability"]
        assert 99 < after < 100, after
    rs(go)


@pytest.mark.tz("M9")
def test_m9_concurrent_repairs_and_tick_keep_invariants(monkeypatch):
    """20 одновременных ремонтов одного бизнеса вместе с тиком: один ремонт, одно списание, durability в [0,100]."""
    from core.models import User

    async def go(db):
        bt = tick_env(monkeypatch, db)
        await ensure_tick(db)
        await db.users.insert_one({"id": "u", "balance_ton": 5, "bonus_balance": 0, "resources": {"biomass": 26}})
        await db.businesses.insert_one(biz("b", durability=50))
        repair = _repair_endpoint(db)
        results = await asyncio.gather(bt.economic_tick(now=NOW),
                                       *(repair("b", User(id="u")) for _ in range(20)), return_exceptions=True)
        repaired = [r for r in results[1:] if isinstance(r, dict)]
        dur = (await db.businesses.find_one({}))["durability"]
        assert 0 <= dur <= 100
        charged = 5 - (await db.users.find_one({}))["balance_ton"]
        assert await db.transactions.count_documents({"tx_type": "repair"}) == 1, \
            f"ремонтов оплачено: {len(repaired)}, списано {charged:.4f} GRAM"
        assert charged == pytest.approx(repaired[0]["cost_paid"])
        assert await assert_no_negatives(db) is None
    rs(go)


# ───────────────────────── M8 ─────────────────────────

def _rows(name):
    path = SIM / name
    assert path.exists(), f"нет результата симуляции {path}"
    return list(csv.DictReader(path.open(encoding="utf-8")))


@pytest.mark.tz("M8")
def test_m8_every_upgrade_step_has_positive_marginal_payback_in_simulation():
    """По симуляции Codex (paired.csv, базовый спрос): каждый шаг апгрейда даёт прирост и окупается."""
    rows = [r for r in _rows("paired.csv") if r["demand"] == "base" and int(r["level"]) > 1]
    assert len(rows) == 189
    bad = [f"{r['type']} L{r['level']}" for r in rows if float(r["delta_game"]) <= 0 or not r["marginal_game_days"]]
    assert not bad, f"{len(bad)} из {len(rows)} шагов без положительного прироста/окупаемости: {bad[:8]}"


@pytest.mark.tz("M8")
def test_m8_upgrade_payback_competitive_with_new_l1_in_simulation():
    """Апгрейд по payback не хуже покупки нового L1 (levels.csv, базовый спрос, где оба срока определены)."""
    rows = [r for r in _rows("levels.csv") if r["demand"] == "base" and int(r["level"]) > 1
            and r["marginal_game_days"] and r["new_L1_days"]]
    assert rows
    worse = [f"{r['type']} L{r['level']}: {float(r['marginal_game_days']):.0f}д > {float(r['new_L1_days']):.0f}д"
             for r in rows if float(r["marginal_game_days"]) > float(r["new_L1_days"])]
    assert not worse, f"{len(worse)} из {len(rows)} шагов окупаются хуже нового L1: {worse[:6]}"


@pytest.mark.tz("M8")
def test_m8_server_payback_upgrade_vs_new_l1_ideal_tables():
    """Серверный расчёт payback.py на табличных ценах: маржинальный срок апгрейда ≤ сроку нового L1."""
    import payback
    from business_config import BUSINESSES

    async def go(db):
        from core.market_price_reference import table_city
        raw = await table_city(db)
        tables = {r: v / payback.CITY for r, v in raw.items()}
        taxes = payback._rates(None)
        worse, total = [], 0
        for btype in BUSINESSES:
            price = payback._map_cost(btype)
            if not price:
                continue
            new_days = payback._days(price, payback.ideal_day(btype, 1, tables, taxes)["profit_city"])
            for lvl in range(1, 10):
                nxt = payback._ideal(btype, lvl, None, tables, taxes).get("next")
                if not nxt:
                    continue
                total += 1
                m = nxt["marginal_days"]
                if m is None or (new_days is not None and m > new_days):
                    worse.append(f"{btype} L{lvl + 1}: {m} > {new_days}")
        assert total
        assert not worse, f"{len(worse)} из {total} шагов хуже нового L1: {worse[:6]}"
    rs(go)


# ───────────────────────── M10 ─────────────────────────

@pytest.mark.tz("M10")
def test_m10_repair_does_not_promise_or_take_repair_kits(monkeypatch):
    """ТЗ M10 разрешает «атомарно списывать repair_kits + $CITY или не обещать их расход».
    Решение владельца: ремонт только за $CITY, ремкомплект — обычный ресурс. Значит расчёт ремонта
    их не объявляет, а сам ремонт не трогает склад и не пишет ресурсный журнал."""
    from business_config import calculate_repair_cost
    from core.models import User

    async def go(db):
        for level in (1, 5, 10):
            assert "repair_kits" not in calculate_repair_cost("helios", level, 100)
        await db.users.insert_many([
            {"id": "u", "balance_ton": 5, "bonus_balance": 0, "resources": {"repair_kits": 10}},
            {"id": "v", "balance_ton": 5, "bonus_balance": 0, "resources": {}}])
        await db.businesses.insert_many([biz("bu", owner="u", durability=50, level=10),
                                         biz("bv", owner="v", durability=50, level=10)])
        repair = _repair_endpoint(db)
        res = await repair("bu", User(id="u"))
        assert "repair_kits_spent" not in res
        assert (await db.users.find_one({"id": "u"}))["resources"]["repair_kits"] == 10
        assert await db.resource_transactions.count_documents({"resource_type": "repair_kits"}) == 0
        await repair("bv", User(id="v"))            # без ремкомплектов ремонт проходит
        assert (await db.businesses.find_one({"id": "bv"}))["durability"] == 100
    rs(go)


@pytest.mark.tz("M10")
def test_m10_published_maintenance_is_really_charged(monkeypatch):
    """Справочник публикует maintenance_daily_ton; тик должен его реально списывать (или не публиковать)."""
    from business_config import get_business_full_stats

    async def go(db):
        bt = tick_env(monkeypatch, db)
        await ensure_tick(db)
        published = get_business_full_stats("helios", 1)["costs"]["maintenance_daily_ton"]
        await db.users.insert_one({"id": "u", "balance_ton": 5, "bonus_balance": 0, "resources": {"biomass": 26}})
        await db.businesses.insert_one(biz("b", elapsed=timedelta(hours=1)))
        await bt.economic_tick(now=NOW)
        spent = 5 - (await db.users.find_one({}))["balance_ton"]
        if published:
            assert spent > 0 or await db.platform_ledger.count_documents({"kind": {"$regex": "maint"}}), \
                f"maintenance {published} GRAM/сутки опубликован, но не списан"
    rs(go)


@pytest.mark.tz("M10")
def test_m10_published_decay_rate_matches_real_spoilage_rule(monkeypatch):
    """/economy/config.midnight_decay_rate должен отражать реальное правило порчи (warehouse_spoilage), либо отсутствовать."""
    import warehouse_spoilage

    async def go(db):
        s = await server_on(db, monkeypatch)
        await db.game_settings.insert_one({"type": warehouse_spoilage.SETTINGS_TYPE, "in_pct": 5.0})
        cfg = await warehouse_spoilage.get_settings(db)
        published = (await s.get_economy_config()).get("midnight_decay_rate")
        if published is not None:
            assert published == pytest.approx(cfg["in_pct"] / 100), \
                f"опубликовано {published}, реальная порча {cfg['in_pct']}%"
    rs(go)
