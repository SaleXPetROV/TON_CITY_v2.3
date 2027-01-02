"""Integration checks with a disposable Mongo replica set, no payment or messaging providers."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest
from fastapi import HTTPException
from core import atomic, wallet, balance
from test_market_commit import listing
from test_wallet_commands import isolated


async def setup(db, monkeypatch):
    import core.sale_notify
    from server_parts import server
    await db.operation_receipts.create_index([("actor",1),("created_at",-1)])
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    monkeypatch.setattr(server, "_get_buyer_free_warehouse", AsyncMock(return_value=1000))
    await db.users.insert_many([{"id":"s","balance_ton":0,"bonus_balance":0,"referrerId":"r"},
                              {"id":"a","balance_ton":10,"bonus_balance":0.012},
                              {"id":"r","balance_ton":0}])
    await db.businesses.insert_many([{"id":u,"level":1,"owner":u,"business_type":"helios"} for u in "as"])
    await db.market_listings.insert_one(dict(listing(),business_id="s"))
    return server


async def pool(db, name="treasury:city", units=1000000, asset="real"):
    await db.wallet_accounts.insert_one({"_id":wallet.key("account",name,asset),
                                        "account":name,"asset":asset,"available":units})


def test_fee_rollback_linked_and_real_loan(monkeypatch):
    import ledger
    async def run(db):
        s = await setup(db,monkeypatch)
        await db.credits.insert_one({"id":"debt","borrower_id":"s","remaining":1,"status":"active",
                                     "salary_deduction_percent":0.25})
        await db.users.update_many({"id":{"$in":["a","s"]}},{"$set":{"wallet_address":"linked"}})
        req = s.BuyFromMarketRequest(listing_id="L",amount=10,request_id="retry")
        user = SimpleNamespace(id="a",wallet_address=None)
        original = ledger.record
        async def fail(*args, **kwargs):
            await original(*args, **kwargs)
            if args[1]=="market_tax":
                raise RuntimeError("after tax")
        monkeypatch.setattr(ledger,"record",fail)
        with pytest.raises(RuntimeError, match="after tax"):
            await s.buy_from_market(req,user)
        assert not await db.transactions.count_documents({})
        assert not await db.platform_ledger.count_documents({})
        assert (await db.credits.find_one({}))["remaining"]==1
        assert (await db.market_listings.find_one({}))["amount"]==10
        assert (await db.users.find_one({"id":"r"}))["balance_ton"]==0
        monkeypatch.setattr(ledger,"record",original)
        result = await s.buy_from_market(req,user)
        assert result == await s.buy_from_market(req,user)
        assert await db.platform_ledger.count_documents({"kind":"market_tax"}) == 1
        assert result["credit_deducted"] > 0
        assert (await db.users.find_one({"id":"s"}))["balance_ton"] <= 0.018
        assert s.quest_engine.fire_sale.call_count == 1
    isolated(run)


def test_buyout_fifty_once_and_paid_in_bonus(monkeypatch):
    """Owner's rule (20 Dec 2026): what the City buys is paid on the bonus balance — no real treasury money moves."""
    async def run(db):
        s = await setup(db,monkeypatch)
        a = SimpleNamespace(id="admin",username="test")
        req=s.AdminBuyoutExecute(items=[{"listing_id":"L","amount":5}],request_id="one")
        await pool(db)
        results=await asyncio.gather(*(s.admin_buyout_execute(req,a) for _ in range(50)))
        assert all(r==results[0] for r in results)
        assert await db.transactions.count_documents({"tx_type":"market_purchase"})==1
        assert (await db.market_listings.find_one({}))["amount"]==5
        assert (await db.wallet_accounts.find_one({"account":"treasury:city"}))["available"]==1000000
        seller = await db.users.find_one({"id":"s"})
        assert seller["balance_ton"]==0 and seller["bonus_balance"]>0
        tx = await db.transactions.find_one({"tx_type":"market_purchase"})
        assert tx["to_balance"]=="bonus" and tx["paid_real"]==0
        req.items[0].amount=2
        with pytest.raises(HTTPException):
            await s.admin_buyout_execute(req,a)
    isolated(run)


def test_city_budget_bonus_roundtrip(monkeypatch):
    import market_maker as mm
    async def run(db):
        s=await setup(db,monkeypatch)
        await pool(db,units=30000)
        await mm.save_config(db,{"player_limits_enabled":False,"bonus_daily_cap_city":30,
            "buy_discount_pct":0,"newbie_buy_enabled":True})
        await db.market_listings.insert_one(listing("L2"))
        await db.mm_daily.insert_one({"day":mm._day()})
        await asyncio.gather(*(mm.run_buy_side(db,s._admin_buyout_apply_sale,only_listing=k) for k in ["L","L2"]))
        # a level-1 seller, yet paid in bonus; the day's bonus cap (30 $CITY) lets one lot through
        assert await db.mm_trades.count_documents({"payout":"bonus"})==1
        assert not await db.mm_trades.count_documents({"payout":"real"})
        assert (await db.wallet_accounts.find_one({"account":"treasury:city"}))["available"]==30000
        seller = await db.users.find_one({"id":"s"})
        assert seller["balance_ton"]==0 and seller["bonus_balance"]>0
    isolated(run)


def test_spot_route_retry_and_cancel(monkeypatch):
    import spot_market as sm
    from fastapi import FastAPI
    import httpx
    async def run(db):
        s=await setup(db,monkeypatch)
        monkeypatch.setattr(sm,"_db",atomic.Database(db))
        monkeypatch.setattr(sm,"_room_units",AsyncMock(return_value=1000))
        monkeypatch.setattr(sm,"_owns_real_business",AsyncMock(return_value=True))
        app=FastAPI()
        app.include_router(sm.create_router(lambda:SimpleNamespace(id="a")))
        body={"side":"buy","order_type":"limit","price":"3.00","resource_id":"energy","amount":20,"request_id":"order"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as api:
            r=await api.post("/market/order",json=body)
            assert r.status_code==200,r.text
            assert (await api.post("/market/order",json=body)).json()==r.json()
            order=await db.market_orders.find_one({})
            assert order["remaining_amount"]==10 and order["escrow_ton"]==pytest.approx(.03)
            for _ in range(2):
                assert (await api.post("/market/cancel",json={"order_id":order["id"]})).status_code==200
            assert (await db.market_orders.find_one({}))["escrow_ton"]==0
            assert await db.transactions.count_documents({"tx_type":"market_purchase"})==1
            seller=await db.users.find_one({"id":"s"})
            assert 0<seller["balance_ton"]<.03 and seller["bonus_balance"]>0
    isolated(run)


def test_withdraw_and_purchase_never_touch_tender():
    async def run(db):
        await db.users.insert_one({"id":"p","balance_ton":10,"frozen_city_for_tenders":1000})
        await db.tender_contracts.insert_one({"id":"hold","status":"ACTIVE","buyer_id":"p","buyer_escrow_deposit":7000})
        doc={"id":"cash","tx_type":"withdrawal","status":"pending","amount_ton":3}
        outcomes=await asyncio.gather(balance.submit_withdrawal(db,"p",3,doc),
            balance.debit_user_split(db,{"id":"p"},3,use_bonus=False),return_exceptions=True)
        assert (await db.users.find_one({}))["balance_ton"] == 7
        assert (await db.transactions.count_documents({}))+int(outcomes[1]["ok"])==1
        await db.tender_contracts.update_one({},{"$set":{"status":"BROKEN"}})
        await db.users.update_one({},{"$set":{"frozen_city_for_tenders":0}})
        await asyncio.gather(*(balance.submit_withdrawal(db,"p",3,doc) for _ in range(10)))
        assert await db.transactions.count_documents({})==1
        assert (await db.users.find_one({}))["balance_ton"] == 7-3*int(outcomes[1]["ok"])
    isolated(run)


def test_daily_payment_does_not_spend_escrow_or_give_bank_principal():
    from core.credit_repayment import daily_charge
    from datetime import datetime, timezone
    async def run(db):
        now=datetime.now(timezone.utc)
        await db.users.insert_many([{"id":"p","balance_ton":10,"tender_reserved_micro":8000000},
                                    {"id":"bank","balance_ton":0}])
        await db.credits.insert_one({"id":"loan","borrower_id":"p","remaining":11,"amount":10,"interest_rate":.1,
                                     "status":"active","lender_id":"bank","lender_type":"bank"})
        assert not await daily_charge(db,"loan","p",3,now)
        results=await asyncio.gather(*(daily_charge(db,"loan","p",2,now) for _ in range(8)))
        assert sum(results)==2
        assert (await db.users.find_one({"id":"bank"}))["balance_ton"]==1
        assert (await db.users.find_one({"id":"p"}))["balance_ton"]==8
    isolated(run)


def test_daily_audit_separates_claims_and_detects_one_gram(monkeypatch):
    import reconciliation as rc
    async def run(db):
        await db.users.insert_one({"id":"p","balance_ton":10,"frozen_city_for_tenders":3000,"bonus_balance":4,"frozen_ton":2})
        await db.market_orders.insert_one({"status":"active","escrow_ton":3,"escrow_bonus_ton":1})
        await db.transactions.insert_many([{"tx_type":"withdrawal","amount":-2,"status":"pending"},
            {"tx_type":"withdrawal","net_amount":1,"status":"completed"},
            {"tx_type":"refund","amount_ton":.5,"status":"pending"}])
        await db.deposits.insert_one({"status":"completed","amount_ton":5})
        await db.credits.insert_one({"status":"active","remaining":7})
        await db.founder_pass_holdings.insert_one({"status":"active","max_payout":12,"paid_total":3})
        await db.seasons.insert_one({"status":"published","seed_ton":3})
        await db.promo_campaigns.insert_one({"status":"active","type":"referral_rally","config":{"prizes_ton":[2,1]}})
        await db.b2b_partners.insert_one({"earn_total":4,"paid_total":1})
        await db.bonus_redemption_cohorts.insert_one({"closed":True,"issued":100,"redeemed":40})
        await db.cash_opening.insert_one({"_id":"reconciled","assets":15,"deposits":0,"withdrawals":0})
        monkeypatch.setattr(rc,"project_wallets",AsyncMock(return_value=["wallet"]))
        monkeypatch.setattr(rc,"onchain_balance",AsyncMock(return_value=20))
        report=await rc.report(db)
        assert report["cash"]["claims"]==19.5 and report["cash"]["difference"]==1
        assert report["cash"]["tender_in_wallets"]==3
        assert not any(a["level"]=="critical" for a in report["alerts"])
        g=report["game"]
        assert (g["bonus_expected"],g["founder_ceiling"],g["rally_prizes"],g["loan_receivables"],g["season_pool"])==(2,9,3,7,3)
        monkeypatch.setattr(rc,"onchain_balance",AsyncMock(return_value=20.01))
        await rc.daily_check(db)
        assert await db.reconciliation_incidents.count_documents({})==1
        assert (await db.reconciliation_runs.find_one({}))["cash"]["difference"]==1.01
        monkeypatch.setattr(rc,"onchain_balance",AsyncMock(return_value=None))
        assert (await rc.report(db))["coverage_ton"] is None
    isolated(run)


def test_admin_adjustments_concurrent_tick_and_replay(monkeypatch):
    monkeypatch.setenv("ADMIN_TWO_PERSON", "1")
    from core import adjustments
    async def run(db):
        s=await setup(db,monkeypatch)
        with pytest.raises(HTTPException):
            await s.finance_admin(SimpleNamespace(id="s"))
        payload={"ticket":"res1","delta":10,"asset":"energy","reason":"support ticket 001"}
        req=await adjustments.propose(db,"one","s",payload)
        assert req==await adjustments.propose(db,"one","s",payload)
        with pytest.raises(HTTPException):
            await adjustments.approve(db,"one",req["id"])
        await asyncio.gather(db.users.update_one({"id":"s"},{"$inc":{"resources.energy":3}}),
                             *(adjustments.approve(db,"two",req["id"]) for _ in range(12)))
        assert (await db.users.find_one({"id":"s"}))["resources"]["energy"]==13
        assert await db.resource_transactions.count_documents({})==1
        req=await adjustments.propose(db,"one","s",dict(payload,asset="real",delta=1,ticket="money"))
        with pytest.raises(HTTPException):
            await adjustments.approve(db,"two",req["id"])
        await pool(db,"pool:adjustments")
        await adjustments.approve(db,"two",req["id"])
        assert await db.wallet_ledger.count_documents({})==2
        assert (await db.users.find_one({"id":"s"}))["balance_ton"]==1
        assert await db.admin_logs.count_documents({})==2
    isolated(run)


def test_founder_requires_pool_and_cap(monkeypatch):
    from core import adjustments
    async def run(db):
        import founder_pass
        await setup(db,monkeypatch)
        await db.founder_pass_holdings.insert_one({"id":"fp","user_id":"s","max_payout":600,"status":"active",
                                                   "share_pct":10,"created_at":"2026-01-01T00:00:00+00:00"})
        await pool(db,"pool:founder",700000000)
        # L8: no published profit report → no variable payout
        p=await adjustments.propose(db,"one","s",{"ticket":"early","asset":"real","delta":10,
                                    "reason":"quarterly yield"},"founder_payout","fp")
        with pytest.raises(HTTPException):
            await adjustments.approve(db,"two",p["id"])
        await db.platform_ledger.insert_one({"kind":"market_tax","dir":"in","ton":6000,"real_ton":6000,
                                             "created_at":"2026-02-01T00:00:00+00:00"})
        rep=await founder_pass.publish_profit_report(db,"2026-Q1","2026-01-01T00:00:00+00:00",
                                                     "2026-04-01T00:00:00+00:00","fin")
        assert rep["eligible_net_profit"]==6000                  # 10 % of it = 600 = the cap
        for ticket,amount in [("first",250),("over",351),("second",350)]:
            p=await adjustments.propose(db,"one","s",{"ticket":ticket,"asset":"real","delta":amount,
                                        "reason":"quarterly yield"},"founder_payout","fp")
            if amount==351:
                with pytest.raises(HTTPException):
                    await adjustments.approve(db,"two",p["id"])
                continue
            await adjustments.approve(db,"two",p["id"])
        assert (await db.users.find_one({"id":"s"}))["balance_ton"]==600
        assert (await db.founder_pass_holdings.find_one({}))["status"]=="completed"
        assert await db.transactions.count_documents({"tx_type":"founder_payout"})==2
        assert await db.platform_ledger.count_documents({"kind":"founder_payout"})==2
    isolated(run)


def test_one_city_cell_twenty_requests_and_rollback(monkeypatch):
    import core.notify
    async def run(db):
        s=await setup(db,monkeypatch)
        monkeypatch.setattr(core.notify,"notify_user",AsyncMock())
        monkeypatch.setattr(s,"calculate_plot_price_in_city",lambda *a:1)
        await db.cities.insert_one({"id":"x","grid":[[1,1]]})
        await db.plot_cells.create_index([("city",1),("x",1),("y",1)],unique=True)
        people=[SimpleNamespace(id=f"p{i}") for i in range(20)]
        await db.users.insert_many([{"id":u.id,"balance_ton":2} for u in people])
        with pytest.raises(HTTPException):
            await s.buy_city_plot("x",0,0,SimpleNamespace(id="r"))
        assert not await db.plots.count_documents({})
        results=await asyncio.gather(*(s.buy_city_plot("x",0,0,u) for u in people),return_exceptions=True)
        assert sum(isinstance(x,dict) for x in results)==1,results
        assert await db.plots.count_documents({"city_id":"x"})==1
        assert await db.users.count_documents({"balance_ton":1})==1
        assert await db.platform_ledger.count_documents({"kind":"land_sale"})==1
    isolated(run)


def test_rental_release_and_finish_with_stale_copy(monkeypatch):
    import rental, core.notify
    async def run(db):
        monkeypatch.setattr(core.notify,"notify_user",AsyncMock())
        await db.users.insert_many([{"id":"owner","balance_ton":0},{"id":"renter","balance_ton":0,"frozen_ton":3}])
        r={"id":"rent","status":"active","days":2,"price_per_day_ton":1,"commission_pct":10,
           "renter_id":"renter","owner_id":"owner","business_id":"biz","released_days":0,"deposit_ton":1}
        await db.rentals.insert_one(dict(r))
        await db.businesses.insert_one({"id":"biz","owner":"renter","rental_id":"rent","durability":100})
        await db.operation_receipts.create_index("actor")
        await rental._release(db,r,1)
        await asyncio.gather(rental._finish(db,r,"renter_ended"),rental._finish(db,r,"term_over"),rental._release(db,r,2))
        assert not (await db.users.find_one({"id":"renter"}))["frozen_ton"]
        assert await db.transactions.count_documents({"tx_type":"rental_unfreeze"})==1
        amounts=[u["balance_ton"] async for u in db.users.find({})]
        fee=(await db.admin_stats.find_one({}))["rental_commission"]
        assert sum(amounts)+fee==pytest.approx(3)
        assert (await db.rentals.find_one({}))["status"]=="ended"
    isolated(run)


def test_task_twenty_verifies_and_capacity(monkeypatch):
    import core.notify, httpx
    from routes.tasks import create_tasks_router
    from fastapi import FastAPI
    async def run(db):
        monkeypatch.setattr(core.notify,"notify_user",AsyncMock())
        await db.users.insert_one({"id":"s","resources":{"energy":1000},"bonus_balance":0})
        await db.tasks.insert_one({"id":"task","action_type":"partner_quest","reward_city":10,
                                   "reward_resources":{"energy":2},"quest_kind":"local","active":True})
        await db.operation_receipts.create_index("actor")
        app=FastAPI()
        app.include_router(create_tasks_router(db,lambda:SimpleNamespace(id="s"),lambda:None)[0])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as api:
            path="/api/tasks/task/verify"
            first=await api.post(path)
            assert first.status_code==409,first.text
            assert not await db.task_completions.count_documents({})
            await db.users.update_one({},{"$set":{"resources.energy":0}})
            res=await asyncio.gather(*(api.post(path) for _ in range(20)))
            assert all(x.status_code==200 for x in res),[x.text for x in res]
            user=await db.users.find_one({})
            assert user["bonus_balance"]==.01 and user["resources"]["energy"]==2
            assert await db.task_completions.count_documents({})==1
            assert await db.resource_transactions.count_documents({})==1
    isolated(run)


def test_land_resale_mixed_replay_and_stale_owner(monkeypatch):
    async def run(db):
        s = await setup(db, monkeypatch)
        await db.users.update_one({"id": "s"}, {"$set": {"b2b_partner_id": "p"}})
        await db.b2b_partners.insert_one({"id": "p", "yield_percent": 100})
        await db.plots.insert_one({"id": "plot", "owner": "s", "city_id": "c", "x": 1, "y": 2})
        buyer, seller = (SimpleNamespace(id=u, username=u, wallet_address=None) for u in "as")
        row = await s.create_land_listing(s.LandListingRequest(plot_id="plot", price=1), seller)
        req = s.BuyLandRequest(listing_id=row["listing"]["id"])
        await db.plots.update_one({}, {"$set": {"owner": "other"}})
        with pytest.raises(HTTPException):
            await s.buy_land_from_market(req, buyer)
        assert not await db.transactions.count_documents({})
        assert (await db.users.find_one({"id":"a"}))["balance_ton"] == 10
        await db.plots.update_one({}, {"$set": {"owner": "s"}})
        result = await s.buy_land_from_market(req, buyer)
        assert result == await s.buy_land_from_market(req, buyer)
        with pytest.raises(HTTPException):
            await s.cancel_land_listing(req.listing_id, seller)
        assert (await db.plots.find_one({}))["owner"] == "a"
        sale = await db.transactions.find_one({"type": "land_purchase"})
        assert sale["paid_bonus"] == 0.012
        assert sale["paid_real"] == 0.988
        assert (await db.b2b_partners.find_one({}))["earn_total"] == sale["tax_real"]
        assert await db.b2b_earnings.count_documents({}) == 1
        assert (await db.users.find_one({"id":"s"}))["balance_ton"] <= 0.988
    isolated(run)


def test_refund_is_atomic_and_for_review_only():
    import reconciliation as rc

    async def run(db):
        async def refund():
            return await rc.resolve_withdrawal(db, SimpleNamespace(id="admin"), "t", "refund")
        row = dict(id="t", tx_type="withdrawal", amount=-3, user_id="a", status="processing")
        await db.transactions.insert_one(row)
        for patch in ({"status":"processing"}, {"status":"needs_review"},
                      {"blockchain_hash":"hash"}, {"blockchain_hash":None,"tx_type":"deposit"}):
            await db.transactions.update_one({}, {"$set":patch})
            with pytest.raises(HTTPException):
                await refund()
            assert (await db.transactions.find_one({}))["status"] != "refunded"
        await db.users.insert_one({"id":"a", "balance_ton":0})
        await db.transactions.update_one({}, {"$set":{"tx_type":"instant_withdrawal"}})
        results = await asyncio.gather(*(refund() for _ in range(10)), return_exceptions=True)
        assert sum(isinstance(r, dict) for r in results) == 1
        assert (await db.users.find_one({}))["balance_ton"] == 3
        assert await db.admin_logs.count_documents({}) == 1
    isolated(run)


def test_finance_scope_and_totp(monkeypatch):
    import pyotp
    from security import totp_crypto

    async def run(db):
        s = await setup(db, monkeypatch)
        admin = SimpleNamespace(id="a", email=None, is_admin=True)
        await db.users.update_one({"id":"a"}, {"$set":{"roles":["support"]}})
        with pytest.raises(HTTPException):
            await s.require_scope("finance")(admin)
        with pytest.raises(HTTPException):
            await s.finance_admin(admin)
        secret = pyotp.random_base32()
        monkeypatch.setattr(totp_crypto, "decrypt_secret", lambda value: secret)
        await db.users.update_one({"id":"a"}, {"$set":{"roles":["finance"],"is_2fa_enabled":True,
                                                     "two_factor_secret":"test"}})
        for headers in ({}, {"X-Admin-TOTP":"invalid"}):
            with pytest.raises(HTTPException):
                await s.get_current_admin_with_2fa(SimpleNamespace(headers=headers), admin)
        request = SimpleNamespace(headers={"X-Admin-TOTP":pyotp.TOTP(secret).now()})
        verified = await s.get_current_admin_with_2fa(request, admin)
        assert await s.finance_admin(await s.require_scope("finance")(verified)) == admin
    isolated(run)


def test_partner_lifetime_funded_and_replayed_once():
    from routes.partner_programs import activate_partner

    async def run(db):
        await db.users.insert_many([{"id":"u","referrerId":"partner"}, {"id":"partner","balance_ton":0}])
        program = {"id":"demo","referrer_user_id":"partner","per_active_user_city":250}
        await db.partner_programs.insert_one(dict(program))
        async def activate():
            return await activate_partner(db, program, "u")
        assert (await activate())["pending"]
        await db.qualified_referrals.insert_one({"_id":"receipt", "type":"qualified_referral",
            "partner":True, "user_id":"u", "referrer_id":"partner", "real":2})
        await db.transactions.insert_one({"id":"receipt", "user_id":"u",
                                          "qualification_state":"qualified", "status":"completed"})
        with pytest.raises(HTTPException):
            await activate()
        assert not await db.partner_program_progress.count_documents({})
        await pool(db, "pool:partner-demo")
        results = await asyncio.gather(*(activate() for _ in range(20)))
        assert sum(r["credited"] for r in results) == 250
        assert (await db.users.find_one({"id":"partner"}))["balance_ton"] == .25
        assert (await db.partner_programs.find_one({}))["paid_city_total"] == 250
        assert await db.partner_program_progress.count_documents({"activated":True}) == 1
        assert await db.platform_ledger.count_documents({"kind":"partner_commission","ton":.25}) == 1
        assert (await db.wallet_accounts.find_one({"account":"pool:partner-demo"}))["available"] == 750000
    isolated(run)


def test_city_seller_limit_race_with_disabled_wait(monkeypatch):
    import market_maker as mm
    async def run(db):
        s = await setup(db, monkeypatch)
        await pool(db)
        await mm.save_config(db, {"player_limits_enabled":False, "buy_discount_pct":0, "player_daily_cap_units":10})
        await db.market_listings.insert_one(listing("L2"))
        await db.mm_daily.insert_one({"day":mm._day()})
        await asyncio.gather(*(mm.run_buy_side(db,s._admin_buyout_apply_sale,only_listing=k) for k in ["L","L2"]))
        assert (await db.wallet_accounts.find_one({"account":"treasury:city"}))["available"] == 1000000
        assert await db.mm_trades.count_documents({"payout":"bonus"}) == 1
        assert (await db.users.find_one({"id":"r"}))["balance_ton"] == 0
    isolated(run)


def test_daily_period_retry_and_single_xp(monkeypatch):
    from datetime import date
    from routes.tasks import create_tasks_router
    from core import timeutil, notify
    from fastapi import FastAPI
    import ads, city_pass, httpx, leagues, quests

    async def run(db):
        today = date(2026, 12, 17)
        monkeypatch.setattr(timeutil, "msk_today", lambda: today)
        monkeypatch.setattr(quests, "has_daily_done", AsyncMock(return_value=True))
        monkeypatch.setattr(ads, "daily_gate", AsyncMock(return_value={"ok":True}))
        monkeypatch.setattr(notify, "notify_user", AsyncMock())
        monkeypatch.setattr(leagues, "activity_bg", Mock())
        monkeypatch.setattr(city_pass, "xp_bg", Mock())
        await db.operation_receipts.create_index("actor")
        await db.users.insert_one({"id":"s", "bonus_balance":0})
        await db.tasks_config.insert_one({"key":"daily_rewards", "rewards":[10,20], "require_bio_link":False})
        app = FastAPI()
        app.include_router(create_tasks_router(db,lambda:SimpleNamespace(id="s"),lambda:None)[0])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as api:
            path = "/api/tasks/daily/claim"
            rows = await asyncio.gather(*(api.post(path) for _ in range(10)))
            assert any(r.status_code == 200 for r in rows), [r.text for r in rows]
            assert (await api.post(path)).status_code == 400
            assert (await db.users.find_one({}))["bonus_balance"] == .01
            assert city_pass.xp_bg.call_count == leagues.activity_bg.call_count == 1
            today = date(2026, 12, 18)
            assert (await api.post(path)).json()["day"] == 2
            assert (await db.users.find_one({}))["bonus_balance"] == pytest.approx(.03)
            assert city_pass.xp_bg.call_count == leagues.activity_bg.call_count == 2
    isolated(run)


def test_city_best_price_not_blocked_by_4999_old_lots(monkeypatch):
    import market_maker as mm
    async def run(db):
        s = await setup(db, monkeypatch)
        await pool(db, units=30000)
        await mm.save_config(db, {"player_limits_enabled":False, "buy_discount_pct":0})
        await db.market_listings.create_index([("status",1), *mm.BUY_ORDER])
        await db.market_listings.create_index("id")
        await db.market_listings.insert_many([dict(listing(f"old-{i}"), price_per_unit=.005,
            created_at="2026-01-03T00:00:00+00:00") for i in range(4999)])
        out = await mm.run_buy_side(db, s._admin_buyout_apply_sale)
        assert out["bought"] == 1
        assert await db.market_listings.count_documents({"status":"active","price_per_unit":.005}) == 4999
        assert (await db.wallet_accounts.find_one({"account":"treasury:city"}))["available"] == 30000
    isolated(run)
