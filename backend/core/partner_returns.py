"""Reconcile confirmed partner purchase reversals against original wallet receipts."""
from fastapi import HTTPException
from core import atomic, wallet
from core.money import number
import ledger

CANCELLED = ["refunded","reversed","chargeback"]


async def indexes(db):
    await db.transactions.create_index([("partner_activation", 1),("partner_return", 1)],
        partialFilterExpression={"partner_activation":{"$exists":True}})
    await db.partner_program_progress.create_index("earning_id",
        unique=True, partialFilterExpression={"earning_id":{"$type":"string"}})


def cancelled(row):
    return row.get("status") in CANCELLED or any(row.get(name) is True for name in CANCELLED)


async def reverse(db, receipt_id):
    async def work(store):
        original = await store.transactions.find_one({"id":receipt_id,"partner_activation":{"$exists":True}})
        if not original or not cancelled(original) or original.get("partner_return"):
            return False
        key = original["partner_activation"]
        progress = await store.partner_program_progress.find_one({"earning_id":key,"activated":True,
            "receipt":receipt_id,"user_id":original["user_id"]})
        payment = await store.transactions.find_one({"_id":key,"tx_type":"partner_commission",
            "receipt":receipt_id, "status":"completed"})
        if not progress or not payment or not payment.get("reversible"):
            raise HTTPException(409,"historical_partner_payment")
        rid, pid = payment["user_id"], progress["program_id"]
        amount = number(payment["amount_ton"])
        if (payment["program_id"] != pid or not amount or number(progress["paid_city"]) != amount*1000
                or key != wallet.key("partner_activation",pid,original["user_id"])):
            raise HTTPException(409,"partner_amount_mismatch")
        stamp = wallet.utc()
        op = wallet.key("partner_return",key)
        await wallet.transfer(store,op,"real",wallet.user(rid),"pool:partner-"+pid,amount,
                              "partner_reversal",key)
        city = float(amount*1000)
        changed = await store.users.update_one({"id":rid,"b2b_earned_city":{"$gte":city}},
                                               {"$inc":{"b2b_earned_city":-city}})
        program = await store.partner_programs.update_one({"id":pid,"paid_city_total":{"$gte":city}},
                                                         {"$inc":{"paid_city_total":-city}})
        if not changed.matched_count or not program.matched_count:
            raise HTTPException(409,"partner_counter_mismatch")
        await store.partner_program_progress.update_one({"_id":progress["_id"]},
            {"$set":{"activated":False,"reversed_at":stamp,"reversal_id":op}})
        await store.transactions.update_one({"_id":original["_id"]},{"$set":{"partner_return":op}})
        await store.transactions.update_one({"_id":key},{"$set":{"status":"reversed","reversal_id":op}})
        await store.qualified_referrals.update_one({"_id":receipt_id},{"$set":{"reversed":True}})
        await store.transactions.insert_one({"_id":op,"id":op,"user_id":rid,"type":"partner_reversal",
            "tx_type":"partner_reversal","status":"completed","amount_ton":-float(amount),
            "program_id":pid,"earning_id":key,"created_at":stamp})
        await ledger.record(store,"partner_reversal",float(amount),user_id=rid,ref=key,
                            breakdown={"receipt":receipt_id,"program_id":pid})
        await store.partner_return_cases.update_one({"_id":receipt_id},{"$set":{"status":"resolved","resolved_at":stamp}})
        return True
    return await atomic.run(db,work)


async def sweep(db, limit=100):
    """Retry insufficient balances last. Never overdraw a partner to close a case."""
    query = {"partner_activation":{"$exists":True},"partner_return":{"$exists":False},
             "$or":[{"status":{"$in":CANCELLED}}]+[{k:True} for k in CANCELLED]}
    count = 0
    async for row in db.transactions.find(query,{"id":1}).sort([("return_checked_at",1),("_id",1)]).limit(limit):
        try:
            count += int(await reverse(db,row["id"]))
        except HTTPException as error:
            stamp = wallet.utc()
            await db.partner_return_cases.update_one({"_id":row["id"]},{"$set":{
                "status":"review","reason":error.detail,"checked_at":stamp}},upsert=True)
            result = await db.transactions.update_one({"_id":row["_id"],"partner_return":{"$exists":False}},
                                                      {"$set":{"return_checked_at":stamp}})
            if not result.matched_count:
                await db.partner_return_cases.update_one({"_id":row["id"]},{"$set":{"status":"resolved"}})
    return count
