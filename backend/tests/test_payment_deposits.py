"""No external calls. Local replica and synthetic Toncenter responses."""
from unittest.mock import AsyncMock
import asyncio
import pytest
from fastapi import HTTPException
from test_wallet_commands import isolated
from core import deposits, adjustments
from payment_monitor import TONPaymentMonitor

SENDER="0:"+"ab"*32
RECIPIENT="0:"+"cd"*32
SETTINGS={"network":"testnet","receiver_address":RECIPIENT}


def candidate(n=1):
    return {"hash":f"{n:064x}","amount":n*10**9,"sender":SENDER,"utime":1700000000+n}


def evidence(n=1):
    src=candidate(n)
    return {"hash":src["hash"],"account":RECIPIENT,"emulated":False,"mc_block_seqno":99,
            "now":src["utime"],"description":{"aborted":False},
            "in_msg":{"source":SENDER,"destination":RECIPIENT,"bounced":False,"value":src["amount"]}}


async def setup(db,monkeypatch):
    import core.notify
    await db.users.insert_one({"id":"p","balance_ton":0,"wallet_address":SENDER})
    mon=TONPaymentMonitor(db)
    mon.distribute_deposit_to_wallets=AsyncMock()
    monkeypatch.setattr(core.notify,"notify_user",AsyncMock())
    async def verify(network,h):
        return evidence(int(h,16)),100
    monkeypatch.setattr(deposits,"evidence",verify)
    await mon.ensure_indexes()
    return mon


@pytest.mark.parametrize("sequence",[[2,1],[1,1,1],[1]*10])
def test_same_event_only_once(monkeypatch,sequence):
    async def run(db):
        mon=await setup(db,monkeypatch)
        await asyncio.gather(*(mon.process_incoming_payment(candidate(i),SETTINGS) for i in sequence))
        await mon.process_incoming_payment(candidate(1),SETTINGS)
        assert (await db.users.find_one({}))["balance_ton"]==sum(set(sequence))
        for coll in (db.platform_ledger,db.deposits,db.transactions):
            assert await coll.count_documents({})==len(set(sequence))
        assert mon.distribute_deposit_to_wallets.call_count==len(set(sequence))
    isolated(run)


def test_wrong_network_contract_amount_destination_and_finality(monkeypatch):
    async def run(db):
        await setup(db,monkeypatch)
        eid=await deposits.detect(db,SETTINGS,candidate(),"p")
        e=await db.chain_events.find_one({"_id":eid})
        for patch in (dict(network="mainnet"),dict(jetton_master=SENDER),dict(nano=1),dict(recipient=SENDER),
                      dict(event_index=1),dict(tx_hash="0"*64)):
            with pytest.raises(HTTPException):
                deposits.validate({**e,**patch},SETTINGS,evidence(),100)
        with pytest.raises(HTTPException):
            deposits.validate(e,SETTINGS,evidence(),99)
        assert not await deposits.credit(db,eid)
        assert (await db.users.find_one({}))["balance_ton"]==0
    isolated(run)


def test_manual_event_requires_two_operators_and_cannot_replay(monkeypatch):
    monkeypatch.setenv("ADMIN_TWO_PERSON", "1")
    async def run(db):
        mon=await setup(db,monkeypatch)
        eid=await deposits.detect(db,SETTINGS,candidate(),"p")
        await deposits.confirm(db,SETTINGS,eid)
        row=await adjustments.propose(db,"maker","p",{"asset":"real","ticket":"case1","delta":1,"reason":"retry after timeout"},
            "manual_deposit_reconciliation",{"event":eid,"hash":candidate()["hash"]})
        with pytest.raises(HTTPException):
            await adjustments.approve(db,"maker",row["id"])
        await adjustments.approve(db,"checker",row["id"])
        await mon.process_incoming_payment(candidate(),SETTINGS)
        assert (await db.users.find_one({}))["balance_ton"]==1
        assert await db.platform_ledger.count_documents({"kind":"manual_deposit_reconciliation"})==1
    isolated(run)


def test_status_without_confirmation_proof_is_not_enough(monkeypatch):
    async def run(db):
        await setup(db,monkeypatch)
        eid = await deposits.detect(db, SETTINGS, candidate(), "p")
        await db.chain_events.update_one({"_id":eid}, {"$set":{"state":"confirmed"}})
        with pytest.raises(HTTPException):
            await deposits.credit(db,eid)
        assert not await db.deposits.count_documents({})
        assert (await db.users.find_one({}))["balance_ton"] == 0
    isolated(run)
