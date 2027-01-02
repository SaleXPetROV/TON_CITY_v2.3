"""Group A fixes: owner's free-business rule, C9 conversion posting, ledger idempotency (L3), funded referral
activation (C8), tender reserve incidents (H1), liabilities (H13), Founder Pass reserve and profit share (L8),
B2B caps / reversal (M15). Real transactions on a disposable replica-set database (GRAM_TEST_MONGO)."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from test_wallet_commands import isolated

NOW = datetime(2026, 12, 16, 13, tzinfo=timezone.utc)


async def account(db, name, asset="real"):
    from core import wallet
    row = await db.wallet_accounts.find_one({"_id": wallet.key("account", name, asset)})
    return int((row or {}).get("available") or 0)


async def fund(db, name, units, asset="real"):
    from core import wallet
    await db.wallet_accounts.insert_one({"_id": wallet.key("account", name, asset), "account": name,
                                         "asset": asset, "available": units})


def lot(key="L", seller="s", amount=10, price=0.003, business="biz-s"):
    return {"id": key, "status": "active", "resource_type": "energy", "seller_id": seller, "business_id": business,
            "price_per_unit": price, "amount": amount, "created_at": "2026-12-17T00:00:00+00:00"}


async def market(db, monkeypatch):
    from server_parts import server
    import core.sale_notify
    await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    notify = AsyncMock()
    monkeypatch.setattr(core.sale_notify, "notify_sale", notify)
    monkeypatch.setattr(server, "_get_buyer_free_warehouse", AsyncMock(return_value=100_000))
    await db.users.insert_many([
        {"id": "s", "username": "s", "balance_ton": 0.0, "bonus_balance": 0.0, "resources": {}, "referrerId": "r"},
        {"id": "r", "username": "r", "balance_ton": 0.0, "bonus_balance": 0.0},
        {"id": "z", "username": "z", "balance_ton": 1.0, "bonus_balance": 0.0, "resources": {}}])
    await db.businesses.insert_many([
        {"id": "biz-s", "owner": "s", "level": 0, "is_zero_business": True, "business_type": "helios"},
        {"id": "biz-z", "owner": "z", "level": 1, "business_type": "helios"}])
    return server, notify


# ───────────────────────── owner's rule: seller with a level-0 business ─────────────────────────
def test_level0_seller_market_sale_paid_bonus_books_real_once_and_counts_lease_bonus(monkeypatch):
    async def run(db):
        s, notify = await market(db, monkeypatch)
        await db.market_listings.insert_one(lot(amount=100))
        req = s.BuyFromMarketRequest(listing_id="L", amount=100, request_id="x")
        first = await s.buy_from_market(req, SimpleNamespace(id="z", wallet_address=None, email=None))
        again = await s.buy_from_market(req, SimpleNamespace(id="z", wallet_address=None, email=None))
        assert again["operation_id"] == first["operation_id"]
        seller = await db.users.find_one({"id": "s"})
        tx = await db.transactions.find_one({"tx_type": "market_purchase"})
        assert seller["balance_ton"] == 0 and seller["bonus_balance"] == pytest.approx(tx["seller_bonus"])
        assert tx["seller_paid_to"] == "bonus" and tx["converted_real"] == pytest.approx(tx["seller_bonus"])
        # the converted real is in the City treasury (wallet posting) and in the ledger, once
        assert await account(db, "treasury:city") == round(tx["converted_real"] * 1e6)
        conv = await db.platform_ledger.find({"kind": "bonus_settlement_real"}).to_list(5)
        assert len(conv) == 1 and conv[0]["operation_id"] == first["operation_id"] and conv[0]["asset"] == "real"
        lines = await db.wallet_ledger.find({}).to_list(10)
        assert {(x["side"], x["account"]) for x in lines} == {("debit", "user:z"), ("credit", "treasury:city")}
        # buyer real paid = seller real (0) + platform real (tax + converted)
        paid = 1.0 - (await db.users.find_one({"id": "z"}))["balance_ton"]
        booked = sum(e["real_ton"] for e in await db.platform_ledger.find({}).to_list(10))
        assert paid == pytest.approx(booked, abs=1e-6)
        # the referrer's cut is bonus and is not taken from the platform's real tax
        ref = await db.users.find_one({"id": "r"})
        assert ref["balance_ton"] == 0
        tax_entry = await db.platform_ledger.find_one({"kind": "market_tax"})
        assert tax_entry["real_ton"] == pytest.approx(tx["tax_real"])
        assert notify.await_args.kwargs["to_bonus"] is True
        # the bonus earned on the free business is counted on it (taken back when the lease ends)
        assert (await db.businesses.find_one({"id": "biz-s"}))["lease_bonus_earned"] == pytest.approx(tx["seller_bonus"])
    isolated(run)


def test_level0_seller_spot_fill_paid_bonus(monkeypatch):
    import spot_market as sm
    from core import atomic

    async def run(db):
        s, _ = await market(db, monkeypatch)
        await db.market_listings.insert_one(lot(amount=10))
        monkeypatch.setattr(sm, "_db", atomic.Database(db))
        monkeypatch.setattr(sm, "_room_units", AsyncMock(return_value=1000))
        app = FastAPI()
        app.include_router(sm.create_router(lambda: SimpleNamespace(id="z", username="z", wallet_address=None)))
        body = {"side": "buy", "order_type": "limit", "price": "3.00", "resource_id": "energy", "amount": 10,
                "request_id": "spot"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            r = await api.post("/market/order", json=body)
            assert r.status_code == 200, r.text
        seller = await db.users.find_one({"id": "s"})
        assert seller["balance_ton"] == 0 and seller["bonus_balance"] > 0
        assert await account(db, "treasury:city") > 0
        assert await db.platform_ledger.count_documents({"kind": "bonus_settlement_real"}) == 1
    isolated(run)


def test_level0_seller_tender_delivery_paid_bonus():
    from core import tender_escrow as te

    async def run(db):
        await db.users.insert_many([{"id": "b", "balance_ton": 10.0, "resources": {}},
                                    {"id": "s", "balance_ton": 10.0, "bonus_balance": 0.0,
                                     "resources": {"energy": 20}}])
        await db.businesses.insert_many([{"id": "biz-s", "owner": "s", "level": 0, "is_zero_business": True,
                                          "business_type": "helios"},
                                         {"id": "biz-b", "owner": "b", "level": 1, "business_type": "helios"}])
        await db.tenders.insert_one({"id": "t", "buyer_id": "b", "total_amount_needed": 100, "status": "OPEN",
                                     "current_filled_amount": 0, "resource_type": "energy"})
        await db.tender_contracts.insert_one({"id": "c", "buyer_id": "b", "seller_id": "s", "tender_id": "t",
            "seller_business_id": "biz-s", "daily_amount": 10, "resource_type": "energy", "status": "PROPOSED",
            "price_per_unit": 10, "tax_rate": .1, "payment_hour": 0})
        await te.accept(db, "c", "b")
        import deliveries
        orig = deliveries.dispatch
        deliveries.dispatch = AsyncMock(return_value=None)
        try:
            c = await db.tender_contracts.find_one({"id": "c"})
            result, fresh = await te.clear_delivery(db, c, datetime.now(timezone.utc))
        finally:
            deliveries.dispatch = orig
        assert fresh and result["seller_paid_to"] == "bonus"
        seller = await db.users.find_one({"id": "s"})
        assert seller["balance_ton"] == 10.0 and seller["bonus_balance"] == pytest.approx(0.09)
        assert await account(db, "treasury:city") == 90_000
        assert await db.platform_ledger.count_documents({"kind": "bonus_settlement_real"}) == 1
        pay_in = await db.transactions.find_one({"type": "contract_payment_in"})
        assert pay_in["seller_paid_to"] == "bonus"
        assert (await db.businesses.find_one({"id": "biz-s"}))["lease_bonus_earned"] == pytest.approx(0.09)
    isolated(run)


# ───────────────────────── L3: ledger idempotency ─────────────────────────
def test_ledger_record_is_idempotent_per_kind_operation_and_payer():
    import ledger

    async def run(db):
        assert await ledger.record(db, "market_tax", 0.1, user_id="u", ref="op", operation_id="op")
        assert not await ledger.record(db, "market_tax", 0.1, user_id="u", ref="op", operation_id="op")
        assert await ledger.record(db, "bonus_settlement_real", 0.2, user_id="u", operation_id="op")
        assert await ledger.record(db, "repair", 0.5, user_id="u", ref="biz", operation_id="r1")
        assert await ledger.record(db, "repair", 0.5, user_id="u", ref="biz", operation_id="r2")   # 2nd repair
        rows = await db.platform_ledger.find({}).to_list(10)
        assert len(rows) == 4 and all(r["operation_id"] and r["asset"] for r in rows)

        async def inside(session):
            return await ledger.record(db, "repair", 0.5, user_id="u", operation_id="r3", session=session)
        from core import wallet
        assert await wallet.transact(db, inside)
        assert await db.platform_ledger.count_documents({"operation_id": "r3"}) == 1
    isolated(run)


def test_plot_dedupe_refund_is_posted_once(monkeypatch):
    from server_parts import server

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_one({"id": "u", "balance_ton": 0.0})
        await db.plots.insert_many([
            {"id": "p1", "owner": "u", "island_id": "i", "x": 1, "y": 1, "purchased_at": "1", "price_ton": 2.0},
            {"id": "p2", "owner": "u", "island_id": "i", "x": 1, "y": 1, "purchased_at": "2", "price_ton": 2.0}])
        out = await server._migrate_dedupe_plots()
        assert out["refunded"] == 1 and out["plots_deleted"] == 1
        assert (await db.users.find_one({"id": "u"}))["balance_ton"] == 2.0
        entry = await db.platform_ledger.find_one({"kind": "plot_refund"})
        assert entry["dir"] == "out" and entry["real_ton"] == 2.0 and entry["operation_id"] == "plot-dedupe:p2"
        await server._migrate_dedupe_plots()
        assert (await db.users.find_one({"id": "u"}))["balance_ton"] == 2.0
    isolated(run)


# ───────────────────────── C8: funded activation ─────────────────────────
async def _referral(db, channel="city", real=2.0, listing=None):
    from core.referral_qualification import purchase
    await db.users.insert_many([
        {"id": "ref", "username": "ref", "balance_ton": 0.0, "wallet_address": "WR"},
        {"id": "buyer", "username": "buyer", "referrerId": "ref", "wallet_address": "WB", "balance_ton": 0.0}])
    await db.promo_campaigns.insert_one({
        "id": "camp", "type": "referral_rally", "status": "active",
        "starts_at": (NOW - timedelta(days=30)).isoformat(), "ends_at": (NOW + timedelta(days=60)).isoformat(),
        "config": {"hold_days": 7, "min_real_ton": 1.5, "per_active_ton": 1.5}})
    extra = {"listing_id": listing, "to_user_id": "seller"} if listing else {}
    await db.transactions.insert_one({"id": "t1", "user_id": "buyer", "type": "land_purchase", "amount_ton": real,
                                      "created_at": NOW.isoformat(), **extra,
                                      **purchase({"ok": True, "from_real": real, "from_bonus": 0.0}, channel)})


def test_activation_from_referral_pool_is_a_wallet_posting():
    from core import referral_qualification as rq

    async def run(db):
        await _referral(db)
        await fund(db, rq.POOL, 5_000_000)
        await rq.evaluate(db, "t1", NOW)
        await rq.evaluate(db, "t1", NOW + timedelta(days=8))
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == pytest.approx(1.5)
        assert await account(db, rq.POOL) == 3_500_000
        entry = await db.platform_ledger.find_one({"kind": "referral_activation"})
        assert entry["breakdown"]["funding"] == "pool"
        assert await db.wallet_ledger.count_documents({"account": rq.POOL, "side": "debit"}) == 1
    isolated(run)


def test_unfunded_activation_waits_and_is_paid_once_when_the_pool_is_funded():
    from core import referral_qualification as rq
    from core import liabilities

    async def run(db):
        await db.users.insert_one({"id": "seller", "balance_ton": 0.0})
        await _referral(db, channel="resale", listing="lst")          # a resale: the platform only got a 0.1 tax
        await db.platform_ledger.insert_one({"kind": "land_market_tax", "dir": "in", "ton": 0.1, "real_ton": 0.1,
                                             "ref": "lst"})
        await rq.evaluate(db, "t1", NOW)
        event = await rq.evaluate(db, "t1", NOW + timedelta(days=8))
        assert event["paid"] is False and event["payout_pending"] == "referral_pool_empty"
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == 0
        assert (await liabilities.commitments(db, 0))["activation_ceiling"] == pytest.approx(1.5)
        assert await rq.retry_pending(db, NOW) == 0
        await fund(db, rq.POOL, 1_500_000)
        results = await asyncio.gather(*(rq.retry_pending(db, NOW) for _ in range(5)), return_exceptions=True)
        assert sum(r for r in results if isinstance(r, int)) == 1, results
        assert (await db.users.find_one({"id": "ref"}))["balance_ton"] == pytest.approx(1.5)
        assert await account(db, rq.POOL) == 0
        assert (await db.qualified_referrals.find_one({}))["paid"] is True
    isolated(run)


# ───────────────────────── H1 / H13 ─────────────────────────
def test_negative_tender_reserve_opens_an_incident_and_blocks_debits():
    from core.balance import debit_user_split
    import reconciliation

    async def run(db):
        await db.users.insert_one({"id": "p", "balance_ton": 10.0, "frozen_city_for_tenders": -2000})
        assert not (await debit_user_split(db, {"id": "p"}, 1, use_bonus=False))["ok"]
        inc = await db.reconciliation_incidents.find_one({"kind": "tender_reserve"})
        assert inc and inc["user_id"] == "p" and inc["status"] == "open"
        rep = await reconciliation.report(db)
        assert any("резервы тендеров" in a["text"] and a["level"] == "critical" for a in rep["alerts"])
    isolated(run)


def test_alliance_treasury_and_founder_reserve_in_the_report():
    from core import liabilities

    async def run(db):
        await db.alliances.insert_many([{"id": "a", "treasury_city": 2500.0},
                                        {"id": "b", "treasury_city": 900.0, "status": "disbanded"}])
        await db.founder_pass_holdings.insert_one({"status": "active", "max_payout": 3, "paid_total": 0})
        await fund(db, "pool:founder", 1_000_000)
        game = await liabilities.commitments(db, 0)
        assert game["alliance_treasury"] == 2.5 and game["founder_reserve"] == 1.0
        assert game["stress_ceiling"] == pytest.approx(5.5)
    isolated(run)


# ───────────────────────── L8: Founder Pass ─────────────────────────
async def _founder(db, slots=10):
    import founder_pass as fp
    tiers = [{"id": "silver", "name": "SILVER", "price": 100, "share_pct": 0.4, "slots_total": slots,
              "active": True, "perks": {}}]
    await db.game_settings.insert_one({"type": fp.SETTINGS_TYPE, "enabled": True, "visibility": "all",
                                       "tiers": tiers, "cap_pct": 300})
    return fp


def test_founder_pass_cap_is_what_the_reserve_covers(monkeypatch):
    import minigame_rewards

    async def run(db):
        monkeypatch.setattr(minigame_rewards, "notify_admin", AsyncMock())
        fp = await _founder(db)
        await db.users.insert_many([{"id": u, "username": u, "balance_ton": 500.0} for u in ("a", "b")])
        view = await fp.player_view(db, {"id": "a"})
        assert view["tiers"][0]["max_payout"] == 100 and view["tiers"][0]["cap_pct"] == 100
        out = await fp.buy(db, {"id": "a", "username": "a"}, "silver")
        assert out["holding"]["max_payout"] == 100
        assert await account(db, fp.POOL) == 100_000_000
        # the finance admin funds the reserve from the City treasury → the next Pass gets the full 300 %
        await fund(db, "treasury:city", 200_000_000)
        from core import wallet
        await wallet.transfer(db, wallet.key("founder-reserve", "T1"), "real", "treasury:city", fp.POOL, 200,
                              "founder_reserve", "T1")
        out = await fp.buy(db, {"id": "b", "username": "b"}, "silver")
        assert out["holding"]["max_payout"] == 300
        st = await fp.reserve_status(db)
        assert st["reserve"] >= st["committed"] == 400
        assert await db.platform_ledger.count_documents({"kind": "founder_pass_sale"}) == 2
    isolated(run)


def test_founder_pass_last_place_race_takes_money_once(monkeypatch):
    import minigame_rewards

    async def run(db):
        monkeypatch.setattr(minigame_rewards, "notify_admin", AsyncMock())
        fp = await _founder(db, slots=1)
        for name in ("wallet_operations", "wallet_accounts", "wallet_ledger", "founder_pass_slots",
                     "founder_pass_holdings", "platform_ledger", "transactions"):
            await db.create_collection(name)      # a live database has them; implicit creation would conflict
        users = [f"u{i}" for i in range(6)]
        await db.users.insert_many([{"id": u, "username": u, "balance_ton": 150.0} for u in users])
        res = await asyncio.gather(*(fp.buy(db, {"id": u, "username": u}, "silver") for u in users),
                                   return_exceptions=True)
        assert sum(isinstance(r, dict) for r in res) == 1
        assert all(isinstance(r, HTTPException) for r in res if not isinstance(r, dict))
        balances = sorted([u["balance_ton"] async for u in db.users.find({})])
        assert balances == [50.0] + [150.0] * 5                     # nobody paid for a place he did not get
        assert await db.founder_pass_holdings.count_documents({}) == 1
    isolated(run)


def test_founder_profit_report_drives_the_payable_amount():
    import founder_pass as fp

    async def run(db):
        await db.platform_ledger.insert_many([
            {"kind": "market_tax", "dir": "in", "real_ton": 1000, "created_at": "2026-10-05T00:00:00+00:00"},
            {"kind": "founder_pass_sale", "dir": "in", "real_ton": 500, "created_at": "2026-10-06T00:00:00+00:00"},
            {"kind": "state_purchase", "dir": "out", "real_ton": 200, "created_at": "2026-10-07T00:00:00+00:00"},
            {"kind": "credit_issued", "dir": "out", "real_ton": 300, "created_at": "2026-10-08T00:00:00+00:00"}])
        rep = await fp.publish_profit_report(db, "2026-Q4", "2026-10-01T00:00:00+00:00",
                                             "2027-01-01T00:00:00+00:00", "fin", taxes=100)
        assert (rep["revenue_real"], rep["expenses_real"], rep["eligible_net_profit"]) == (1000, 200, 700)
        with pytest.raises(HTTPException):
            await fp.publish_profit_report(db, "2026-Q4", "2026-10-01T00:00:00+00:00",
                                           "2027-01-01T00:00:00+00:00", "fin")
        hold = {"share_pct": 10, "max_payout": 50, "paid_total": 20, "created_at": "2026-09-01T00:00:00+00:00"}
        assert await fp.entitlement(db, hold) == {"entitled": 50, "payable": 30}     # 70 capped at 50
        late = {**hold, "created_at": "2027-02-01T00:00:00+00:00"}
        assert (await fp.entitlement(db, late))["entitled"] == 0
        with pytest.raises(HTTPException):
            await fp.check_payout(db, hold, 31)
        await fp.check_payout(db, hold, 30)
    isolated(run)


# ───────────────────────── M15 ─────────────────────────
def test_b2b_caps_are_configurable_and_reversal_takes_income_back():
    import b2b_partners as b2b

    async def run(db):
        await db.b2b_partners.insert_one({"id": "p", "partner_code": "pc", "yield_percent": 50, "sales_percent": 10,
                                          "per_user_cap_ton": 0.1})
        await db.users.insert_many([{"id": "ref", "b2b_partner_id": "p"}, {"id": "buyer", "b2b_partner_id": "p"}])
        await db.admin_settings.insert_one({"type": b2b.CAPS_TYPE, "partner_cap_ton": 0.5})
        paid = [await b2b.credit_yield(db, "ref", 1.0, 0.07, "buyer", ref=f"op{i}") for i in range(3)]
        assert sum(paid) == pytest.approx(0.1)                       # the partner's per-player cap
        land = await b2b.credit_land_sale(db, "buyer", 2.0, ref="plot")
        assert land == pytest.approx(0.1)
        assert (await db.b2b_partners.find_one({}))["earn_total"] == pytest.approx(0.2)
        assert await b2b.reverse_earnings(db, ref="plot", reason="refund") == pytest.approx(0.1)
        assert await b2b.reverse_earnings(db, ref="plot", reason="refund") == 0
        assert (await db.b2b_partners.find_one({}))["earn_total"] == pytest.approx(0.1)
        assert await db.platform_ledger.count_documents({"kind": "partner_reversal"}) == 1
        # the budget freed by the reversal can be used again
        assert await b2b.credit_land_sale(db, "buyer", 2.0, ref="plot2") == pytest.approx(0.1)
    isolated(run)
