"""Financial regression suite. Disposable localhost replica only."""
import asyncio
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
from core import atomic, loan_funding as loans, wallet
from core.credit_repayment import apply_credit_deduction, daily_charge
from test_wallet_commands import isolated, balanced
from test_stage5 import pool

borrower = SimpleNamespace(id="a",wallet_address=None)
owner = SimpleNamespace(id="b",wallet_address=None)


async def setup(db, monkeypatch, real=4):
    from server_parts import server
    monkeypatch.setattr(server,"db",db)
    await loans.indexes(db)
    for name in ("operation_receipts","wallet_accounts","wallet_operations","wallet_ledger","platform_ledger"):
        await db.create_collection(name)
    await db.users.insert_many([{"id":"a","balance_ton":2},{"id":"b","balance_ton":5}])
    await db.businesses.insert_many([{"id":"biz","owner":"a","level":1,"business_type":"helios"},
        {"id":"bank","owner":"b","level":1,"business_type":"gram_bank","durability":100}])
    await db.transactions.insert_one({"id":"purchase","type":"business_purchase","business_id":"biz",
        "user_id":"a","status":"completed","from_real":real,"from_bonus":100,"created_at":wallet.utc()})
    return server


def request(s, key="issue", bank="government", amount=1):
    return s.CreditSystemRequest(request_id=key,collateral_business_id="biz",amount=amount,
                                 salary_deduction_percent=20,lender_type=bank)


def test_empty_fund_no_issuance_and_bonus_excluded(monkeypatch):
    async def run(db):
        s = await setup(db,monkeypatch,real=0)
        assert (await s.calculate_max_credit("biz",borrower))["max_credit"] == 0
        with pytest.raises(HTTPException):
            await s.apply_for_credit(request(s),borrower)
        await db.transactions.update_one({},{"$set":{"from_real":4}})
        assert (await s.calculate_max_credit("biz",borrower))["max_credit"] == 1.2
        with pytest.raises(HTTPException) as exc:
            await s.apply_for_credit(request(s),borrower)
        assert exc.value.detail == "insufficient_account_balance"
        assert not await db.credits.count_documents({})
        assert (await db.users.find_one({"id":"a"}))["balance_ton"] == 2
        assert not await db.operation_receipts.count_documents({})
    isolated(run)


def test_one_live_pledge_and_manual_replay(monkeypatch):
    async def run(db):
        s = await setup(db,monkeypatch)
        await pool(db,loans.GOV,3000000)
        results = await asyncio.gather(*(s.apply_for_credit(request(s,str(i)),borrower) for i in range(20)),
                                       return_exceptions=True)
        wins = [i for i,v in enumerate(results) if isinstance(v,dict)]
        assert len(wins)==1,results
        assert all(isinstance(v,(HTTPException,dict)) for v in results)
        win = wins[0]
        assert await s.apply_for_credit(request(s,str(win)),borrower) == results[win]
        assert await loans.available(db,loans.GOV)==2
        cid = results[win]["credit_id"]
        await db.credits.update_one({},{"$set":{"status":"overdue","overdue_since":wallet.utc(),"is_doubled_rate":True}})
        await asyncio.gather(*(s.repay_credit(cid,"small",.001,borrower) for _ in range(10)))
        row = await db.credits.find_one({})
        assert row["status"]=="overdue" and row["paid"]==.001
        assert await loans.outstanding_hold(db,{"id":"a"})==1.149
        await s.repay_credit(cid,"cure",.009,borrower)
        assert (await db.credits.find_one({}))["status"]=="active"
        assert await loans.outstanding_hold(db,{"id":"a"})==0
        await s.repay_credit(cid,"final",0,borrower)
        assert await loans.available(db,loans.GOV)==3.15
        assert (await db.users.find_one({"id":"a"}))["balance_ton"]==1.85
        assert (await db.credits.find_one({}))["principal_paid"] == 1
        await balanced(db)
    isolated(run)


def test_bank_consent_and_principal_returns_to_origin(monkeypatch):
    async def run(db):
        s = await setup(db,monkeypatch)
        reserve = s.BankReserveRequest(request_id="fund",amount=1)
        with pytest.raises(HTTPException):
            await s.credit_bank_reserve("bank",reserve,borrower)
        await s.credit_bank_reserve("bank",reserve,owner)
        await s.credit_bank_reserve("bank",reserve,owner)
        row = await s.apply_for_credit(request(s,bank="bank"),borrower)
        cid = row["credit_id"]
        assert await loans.available(db,loans.bank_pool("bank","b"))==0
        now = datetime.now(timezone.utc)
        charges = await asyncio.gather(*(daily_charge(db,cid,"a",.1,now) for _ in range(8)))
        assert sum(charges)==.1
        await atomic.run(db,lambda store:apply_credit_deduction(store,"a",2))
        await s.repay_credit(cid,"rest",0,borrower)
        assert await loans.available(db,loans.bank_pool("bank","b"))==1
        assert await loans.available(db,loans.GOV)==0
        assert (await db.users.find_one({"id":"b"}))["balance_ton"]==4.2
        await s.credit_bank_reserve("bank",s.BankReserveRequest(request_id="release",amount=1,release=True),owner)
        assert (await db.users.find_one({"id":"b"}))["balance_ton"]==5.2
        await balanced(db)
    isolated(run)


def test_credit_501_and_second_worker(monkeypatch):
    import background_tasks as jobs
    async def run(db):
        monkeypatch.setattr(jobs,"_get_shared_db",lambda:db)
        await db.users.insert_one({"id":"last","balance_ton":5,"total_income":2})
        await db.credits.insert_many([{"id":str(i),"status":"active","remaining":2,"borrower_id":"nobody"}
                                     for i in range(500)])
        await db.credits.insert_one({"id":"501","status":"active","remaining":2,"borrower_id":"last",
                                     "salary_deduction_percent":.25,"created_at":wallet.utc()})
        await jobs.process_credits()
        await jobs.process_credits()
        assert (await db.users.find_one({"id":"last"}))["balance_ton"]==4.5
        assert await db.transactions.count_documents({"credit_id":"501"}) == 1
    isolated(run)


def test_partner_refund_recovery_concurrent_and_historical(monkeypatch):
    from routes.partner_programs import activate_partner
    from core.partner_returns import indexes, sweep
    async def run(db):
        await indexes(db)
        await db.users.insert_many([{"id":"u","referrerId":"p"},{"id":"p","balance_ton":0}])
        program = {"id":"pr","referrer_user_id":"p","per_active_user_city":250}
        await db.partner_programs.insert_one(dict(program))
        await pool(db,"pool:partner-pr")
        await db.qualified_referrals.insert_one({"_id":"receipt","user_id":"u","partner":True,"referrer_id":"p",
                                                 "real":4,"type":"qualified_referral"})
        await db.transactions.insert_one({"id":"receipt","user_id":"u","status":"completed","qualification_state":"qualified"})
        assert (await activate_partner(db,program,"u"))["credited"]==250
        assert await sweep(db)==0
        await db.transactions.update_one({"id":"receipt"},{"$set":{"status":"refunded"}})
        await db.users.update_one({"id":"p"},{"$set":{"balance_ton":0}})
        assert await sweep(db)==0
        assert await db.partner_return_cases.count_documents({"status":"review"}) == 1
        assert await loans.available(db,"pool:partner-pr")==.75
        await db.users.update_one({"id":"p"},{"$set":{"balance_ton":.25}})
        assert sum(await asyncio.gather(*(sweep(db) for _ in range(10)))) == 1
        assert await loans.available(db,"pool:partner-pr")==1
        assert (await db.partner_programs.find_one({}))["paid_city_total"]==0
        assert (await db.users.find_one({"id":"p"}))["b2b_earned_city"]==0
        assert await db.partner_return_cases.count_documents({"status":"resolved"}) == 1
        assert await db.platform_ledger.count_documents({"kind":"partner_reversal"}) == 1
        assert (await activate_partner(db,program,"u"))["credited"] == 0
        assert await sweep(db)==0
        await balanced(db)
    isolated(run)


def test_recipe_two_workers_restart_invalid_write_and_rollback(monkeypatch):
    import os
    import sys
    from core import recipe_versions as versions
    import business_config as bc
    from copy import deepcopy
    previous = deepcopy((bc.BUSINESS_LEVELS,bc.UPGRADE_COSTS_TABLE,bc.DURABILITY_OVERRIDES))
    monkeypatch.setattr(versions,"_loaded",None)
    program = """
import asyncio,sys
from motor.motor_asyncio import AsyncIOMotorClient
from core import recipe_versions
import business_config as bc
async def run():
    client=AsyncIOMotorClient(sys.argv[1])
    db=client[sys.argv[2]]
    for _ in range(3):
        if not await asyncio.to_thread(sys.stdin.readline):
            break
        print(await recipe_versions.sync(db, bootstrap=True), bc.get_production("helios",1),flush=True)
    client.close()
asyncio.run(run())
"""
    async def run(db):
        await db.business_config_overrides.insert_one({"business_type":"helios","production":{"1":123}})
        assert await versions.sync(db,bootstrap=True)==0
        async def worker():
            return await asyncio.create_subprocess_exec(sys.executable,"-c",program,os.environ["GRAM_TEST_MONGO"],db.name,
                stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
        async def read(proc):
            proc.stdin.write(b"read\n")
            await proc.stdin.drain()
            return (await asyncio.wait_for(proc.stdout.readline(),30)).decode().strip()
        processes = [await worker(),await worker()]
        try:
            assert await asyncio.gather(*(read(p) for p in processes)) == ["0 123","0 123"]
            with pytest.raises(HTTPException):
                await versions.publish(db,"admin",0,"helios",{"production":{"1":99},"durability":{"shifts_per_100":"nan"}})
            assert bc.get_production("helios",1)==123
            outcomes=await asyncio.gather(*(versions.publish(db,"admin",0,"helios",{"production":{"1":n}})
                                           for n in (234,345)),return_exceptions=True)
            assert sum(v==1 for v in outcomes)==1
            assert sum(getattr(v,"status_code",0)==409 for v in outcomes)==1
            value=bc.get_production("helios",1)
            assert value in (234,345)
            processes.append(await worker())
            assert await asyncio.gather(*(read(p) for p in processes)) == [f"1 {value}"]*3
            assert await versions.publish(db,"admin",1,restore=0)==2
            assert await asyncio.gather(*(read(p) for p in processes)) == ["2 123"]*3
            assert await db.recipe_versions.count_documents({})==3
            assert bc.get_production("helios",1)==123
        finally:
            for proc in processes:
                proc.stdin.close()
                await proc.wait()
    try:
        isolated(run)
    finally:
        versions.install(previous)


def test_all_default_recipes_can_be_saved():
    import business_config as bc
    from core import recipe_versions as versions
    for row in bc.get_business_config_matrix():
        patch = {field:{str(x["level"]):x[field] for x in row["levels"] if x.get(field) is not None}
                 for field in ("production","storage","consumption","upgrade")}
        versions.normalize(row["business_type"],{},patch)


def test_readonly_legacy_report_hides_player_details():
    from scripts.financial_preflight import findings
    async def run(db):
        await db.users.insert_one({"id":"private","email":"private@example.test","balance_ton":-1,
                                   "resources":{"energy":-3,"steel":1}})
        await db.wallet_accounts.insert_one({"available":-1})
        await db.partner_program_progress.insert_many([{"program_id":"p","user_id":"private"},
            {"program_id":"p","user_id":"private","period_id":"lifetime"}])
        await db.credits.insert_many([{"status":s,"collateral_business_id":"pledge"} for s in ("active","overdue","paid")])
        rows = [r async for r in findings(db)]
        assert len(rows)==5 and "private" not in str(rows)
        assert sorted(r["count"] for r in rows if r["issue"]=="duplicate")==[2,2]
        assert (await db.users.find_one({}))["balance_ton"] == -1
    isolated(run)


def test_failed_accounting_rolls_back_loan(monkeypatch):
    import ledger
    async def run(db):
        s = await setup(db,monkeypatch)
        await pool(db,loans.GOV)
        monkeypatch.setattr(ledger,"record",AsyncMock(side_effect=RuntimeError("ledger offline")))
        with pytest.raises(RuntimeError,match="ledger offline"):
            await s.apply_for_credit(request(s),borrower)
        assert await loans.available(db,loans.GOV)==1
        assert (await db.users.find_one({"id":"a"}))["balance_ton"]==2
        for collection in (db.credits,db.wallet_operations,db.operation_receipts,db.wallet_ledger):
            assert not await collection.count_documents({})
    isolated(run)


def test_historical_partner_refund_requires_review():
    from core.partner_returns import sweep

    async def run(db):
        await db.transactions.insert_many([
            {"id": "receipt", "user_id": "u", "status": "chargeback", "partner_activation": "old"},
            {"_id": "old", "tx_type": "partner_commission", "receipt": "receipt", "status": "completed"},
        ])
        await db.partner_program_progress.insert_one({
            "earning_id": "old", "activated": True, "receipt": "receipt", "user_id": "u"
        })
        assert await sweep(db) == 0
        case = await db.partner_return_cases.find_one({"_id": "receipt"})
        assert case["status"] == "review" and case["reason"] == "historical_partner_payment"
        assert await db.partner_program_progress.count_documents({"activated": True}) == 1
        assert await db.wallet_operations.count_documents({}) == 0
    isolated(run)


def test_bank_sale_keeps_original_reserve_and_reconciles_claims(monkeypatch):
    from core.liabilities import snapshot

    async def run(db):
        s = await setup(db, monkeypatch)
        await s.credit_bank_reserve("bank", s.BankReserveRequest(request_id="fund", amount=1), owner)
        cash, _ = await snapshot(db, assets=7, real=6, bonus=0, pending=0)
        assert cash["claims"] == 7 and cash["bank_reserves"] == 1
        await db.businesses.update_one({"id": "bank"}, {"$set": {"owner": "a"}})
        release = s.BankReserveRequest(request_id="release", amount=1, release=True)
        with pytest.raises(HTTPException):
            await s.credit_bank_reserve("bank", release, borrower)
        await s.credit_bank_reserve("bank", release, owner)
        assert (await db.users.find_one({"id": "b"}))["balance_ton"] == 5
        cash, _ = await snapshot(db, assets=7, real=7, bonus=0, pending=0)
        assert cash["claims"] == 7 and cash["bank_reserves"] == 0
        await balanced(db)
    isolated(run)


def test_refunded_repurchase_does_not_restore_old_collateral(monkeypatch):
    async def run(db):
        s = await setup(db, monkeypatch)
        await db.transactions.insert_one({"type": "business_purchase", "user_id": "a",
            "details": {"business_id": "biz"}, "status": "refunded", "from_real": 8,
            "created_at": "2099-01-01T00:00:00+00:00"})
        assert (await s.calculate_max_credit("biz", borrower))["max_credit"] == 0
    isolated(run)
