import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from core import referral_qualification as q
from routes.partner_programs import land_purchase_count
from test_wallet_commands import isolated
import promo_service as promo

NOW = datetime.now(timezone.utc)


async def setup(db, **buyer):
    await q.indexes(db)
    await db.users.insert_many([{"id":"a","balance_ton":0,"last_ip":"same","referral_override_active":99},
                               {"id":"b","referrerId":"a","last_ip":"same", **buyer}])
    campaign = {"id":"camp","type":"referral_rally","status":"active",
                "starts_at":(NOW-timedelta(days=1)).isoformat(), "ends_at":(NOW+timedelta(days=2)).isoformat(),
                "config":{"per_active_ton":1.5,"min_real_ton":2,"hold_days":8}}
    await db.promo_campaigns.insert_one(campaign.copy())
    return campaign


def tx(key, real=3, **options):
    return {"id":key,"type":"land_purchase","user_id":"b","amount_ton":-5,"created_at":NOW.isoformat(),
            **q.purchase({"ok":True,"from_real":real,"from_bonus":5-real},"island"), **options}


def test_only_one_activation_after_hold_even_with_replays():
    async def run(db):
        camp = await setup(db)
        await db.transactions.insert_many([tx("one",2),tx("two")])
        await q.process(db, NOW)
        await q.process(db, NOW + timedelta(days=7))
        assert await land_purchase_count(db, "b") == 0
        with pytest.raises(HTTPException):
            await promo.freeze_campaign(db, camp)
        await asyncio.gather(*(q.evaluate(db, k, NOW+timedelta(days=8)) for k in ["one","two"]*10))
        assert await land_purchase_count(db, "b") == 2
        assert await land_purchase_count(db, "b", (NOW+timedelta(hours=1)).isoformat()) == 0
        assert await db.platform_ledger.count_documents({"kind":"referral_activation"}) == 1
        assert await db.transactions.count_documents({"tx_type":"referral_activation_bonus"}) == 1
        assert (await db.users.find_one({"id":"a"}))["balance_ton"] == 1.5
        assert (await promo.compute_user_referral_stats(db, "a")) == {"rank":1,"active":1,"total":1}
        frozen = await promo.freeze_campaign(db,camp)
        assert [x["active_count"] for x in frozen["winners"]] == [1]
    isolated(run)


def test_refunds_trial_and_missing_funding_never_activate():
    async def run(db):
        camp = await setup(db)
        await db.transactions.insert_many([tx("bonus",0), tx("small",1.9), tx("trial",is_trial=True),
            tx("free",is_zero_business=True), tx("bad",from_bonus=12), tx("back"), tx("refund"),tx("reversed")])
        await q.process(db,NOW)
        for key, fields in [("back",{"chargeback":True}),("refund",{"status":"refunded"}),("reversed",{"reversed":True})]:
            await db.transactions.update_one({"id":key},{"$set":fields})
        await q.process(db,NOW+timedelta(days=9))
        assert await db.transactions.count_documents({"qualification_state":"cancelled"}) == 3
        assert await db.qualified_referrals.count_documents({}) == 0
        assert (await promo.freeze_campaign(db,camp))["winners"] == []
    isolated(run)


def test_shared_device_goes_to_review():
    async def run(db):
        await setup(db)
        await db.user_devices.insert_many([{"user_id":u,"dev":"x","kind":"id"} for u in "ab"])
        await db.transactions.insert_one(tx("one"))
        await q.process(db,NOW)
        await q.process(db,NOW+timedelta(days=9))
        assert (await db.transactions.find_one({"id":"one"}))["qualification_reason"] == "device"
        assert not await db.qualified_referrals.count_documents({})
        with pytest.raises(HTTPException):
            await q.recheck_review(db, "one", "a", "support ticket 74")
        await db.user_devices_ignored.insert_one({"dev":"x"})
        await q.recheck_review(db, "one", "support", "support ticket 74")
        await q.process(db, NOW+timedelta(days=10))
        assert await db.qualified_referrals.count_documents({"paid":True}) == 1
    isolated(run)


def test_partner_and_previously_paid_get_no_second_reward():
    async def run(db):
        await setup(db)
        await db.partner_programs.insert_one({"referrer_user_id":"a","active": True})
        await db.transactions.insert_many([tx("one"),tx("two")])
        await q.process(db,NOW)
        first = await q.evaluate(db,"one",NOW+timedelta(days=8))
        assert first["partner"] and not first["paid"]
        await db.partner_programs.delete_many({})
        await db.transactions.insert_one({"tx_type":"referral_activation_bonus","referred_user_id":"b"})
        assert not (await q.evaluate(db,"two",NOW+timedelta(days=8)))["paid"]
        assert not await db.platform_ledger.count_documents({})
    isolated(run)


def test_encrypted_shared_wallet_and_rollback_on_ledger_failure():
    async def run(raw):
        from core.pii_crypto import EncryptedDatabase, PIICipher
        from pymongo.errors import DuplicateKeyError
        import os
        db = EncryptedDatabase(raw, PIICipher(os.urandom(32),os.urandom(32)))
        await setup(db, wallet_address="link")
        await db.users.update_one({"id":"a"},{"$set":{"wallet_address":"link"}})
        await db.transactions.insert_one(tx("one"))
        await q.process(db,NOW)
        await q.process(db,NOW+timedelta(days=9))
        assert (await db.transactions.find_one({"id":"one"}))["qualification_reason"] == "wallet"
        await db.users.update_one({"id":"b"},{"$set":{"wallet_address":"independent"}})
        await q.recheck_review(db,"one","staff","ticket 12")
        await db.platform_ledger.insert_one({"_id":"referral_activation:b"})
        with pytest.raises(DuplicateKeyError):
            await q.evaluate(db,"one",NOW+timedelta(days=9))
        assert (await db.users.find_one({"id":"a"}))["balance_ton"] == 0
        assert (await db.transactions.find_one({"id":"one"}))["qualification_state"] == "hold"
        assert not await db.qualified_referrals.count_documents({})
        assert not (await db.users.find_one({"id":"b"})).get("referral_activation_paid")
    isolated(run)
