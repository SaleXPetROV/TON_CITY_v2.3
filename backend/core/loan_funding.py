"""Contract version 2. Only committed real payments can back an asset or a loan."""
from decimal import Decimal
from fastapi import HTTPException
from core import wallet
from core.money import number, micros, credit, grams, debit

OPEN = ["active", "overdue"]
GOV = "treasury:credit"


async def indexes(db):
    await db.credits.create_index("collateral_business_id", unique=True, name="one_live_pledge",
        partialFilterExpression={"status": {"$in": OPEN}, "collateral_business_id": {"$type": "string"}})
    await db.credits.create_index([("status", 1), ("_id", 1)])
    await db.credits.create_index([("borrower_id", 1), ("status", 1)])
    await db.transactions.create_index([("user_id", 1), ("business_id", 1), ("created_at", -1)])
    await db.transactions.create_index([("user_id", 1), ("details.business_id", 1), ("created_at", -1)])


def units(value):
    try:
        n = micros(value)
        if not n:
            raise ValueError()
        return n
    except (ValueError, ArithmeticError):
        raise HTTPException(422, "invalid_credit_amount")


async def valuation(db, business, uid):
    """Stop at latest acquisition. Never add land list prices or unverified historic payments."""
    bid = business["id"]
    query = {"user_id":uid,
             "$or":[{"business_id":bid},{"details.business_id":bid}],
             "type":{"$in":["business_upgrade","business_purchase","business_build","land_purchase"]}}
    paid = Decimal(0)
    levels = set()
    async for tx in db.transactions.find(query).sort([("created_at",-1),("_id",-1)]):
        details = tx.get("details") or {}
        acquisition = tx["type"] != "business_upgrade" or details.get("zero_to_one")
        if tx.get("status") == "completed" and not any(tx.get(k) for k in ("refunded","reversed","chargeback","is_trial","is_zero_business")):
            level = details.get("new_level")
            if acquisition or (isinstance(level,int) and 1 < level <= business.get("level",1) and level not in levels):
                paid += credit(tx.get("from_real") or 0)
                levels.add(level)
        if acquisition:
            break
    # Keep existing 30% LTV as a ceiling. Never increase value for high asking prices.
    from business_config import BUSINESSES
    base = number((BUSINESSES.get(business.get("business_type")) or {}).get("base_cost_ton")
                  or business.get("base_cost_ton") or 0)
    ceiling = base * max(1, int(business.get("level", 1)))
    value = min(paid, ceiling)
    return float(value), float(credit(value * Decimal("0.30")))


async def available(db, account):
    row = await db.wallet_accounts.find_one({"_id":wallet.key("account",account,"real")})
    return float(grams((row or {}).get("available", 0)))


def bank_pool(bank_id, owner_id):
    return "pool:bank-" + wallet.digest([bank_id, owner_id])


async def bank_owner(db, bank):
    owner = bank.get("owner")
    if not owner:
        raise HTTPException(409, "bank_owner_missing")
    row = await db.users.find_one({"id":owner}) or await db.users.find_one({"wallet_address":owner})
    if not row:
        raise HTTPException(409, "bank_owner_missing")
    return row


async def reserve_bank(db, uid, bank_id, amount, release, op):
    """Participation is funded explicitly by the bank owner, never by a borrower's request."""
    bank = await db.businesses.find_one({"id":bank_id, "business_type":"gram_bank"})
    if not release and (not bank or (await bank_owner(db, bank))["id"] != uid):
        raise HTTPException(403,"bank_owner_required")
    pool = bank_pool(bank_id, uid)
    src, dst = (pool, wallet.user(uid)) if release else (wallet.user(uid), pool)
    units(amount)
    await wallet.transfer(db, op, "real", src, dst, amount, "bank_reserve", bank_id)
    return {"available":await available(db, pool)}


def minimum(principal, settings):
    rate = number((settings or {}).get("minimum_payment_pct", 1))
    if not 0 < rate <= 100:
        raise HTTPException(409, "invalid_minimum_payment")
    return float(min(number(principal), debit(number(principal) * rate / 100)))


async def outstanding_hold(db, user):
    match = [{"borrower_id":user["id"]}]
    if user.get("wallet_address"):
        match.append({"borrower_wallet":user["wallet_address"]})
    held = Decimal(0)
    async for loan in db.credits.find({"$or":match, "status":{"$in":OPEN}}):
        due = loan.get("withdrawal_reserve") or 0
        if loan["status"] == "overdue":
            due = max(due, loan.get("remaining") or 0)
        held += number(due)
    return float(held)


async def collect(db, loan, amount, stamp, channel, *, payer=None, day=None):
    """Run inside the caller's transaction. Principal returns to its original account."""
    from core import atomic
    import ledger
    if not atomic.active():
        raise RuntimeError("loan_transaction_required")
    uid, cid = loan["borrower_id"], loan["id"]
    n = units(amount)
    prior = micros(loan.get("paid",0))
    left = units(loan["remaining"]) - n
    if left < 0:
        raise HTTPException(409,"payment_exceeds_debt")
    interest = min(n, max(0, micros(loan["total_debt"]) - micros(loan["amount"]) - prior))
    principal = min(n-interest, max(0, micros(loan["amount"])-micros(loan.get("principal_paid",0))))
    penalty = n - interest - principal
    bank = loan["lender_type"] == "bank"
    origin = loan["funding_account"]
    source = wallet.user(payer or uid)
    op = wallet.key("loan_payment",cid,prior)
    async def move(cmd):
        if principal:
            await cmd.move("real",source,origin,principal)
        if interest:
            await cmd.move("real",source,wallet.user(loan["lender_id"]) if bank else GOV,interest)
        if penalty:
            await cmd.move("real",source,GOV,penalty)
        return {"principal":principal, "interest":interest, "penalty":penalty}
    await wallet.execute(db,op,source,"credit_payment",cid,[n,channel,origin],move)
    remaining = float(grams(left))
    changes = {"paid":float(grams(prior+n)), "remaining":remaining, "last_payment":stamp,
               "principal_paid":float(grams(micros(loan.get("principal_paid",0))+principal))}
    if day:
        changes["charged_day"] = day
    if not left:
        changes.update(status="paid",is_doubled_rate=False,overdue_since=None)
    elif loan["status"] == "overdue":
        accumulated = micros(loan.get("cure_paid",0)) + n
        changes["cure_paid"] = float(grams(accumulated))
        if accumulated >= units(loan["minimum_payment"]):
            changes.update(status="active",is_doubled_rate=False,overdue_since=None,cure_paid=0)
    if loan["status"] == "active":
        cumulative = micros(loan.get("installment_paid",0)) + n
        changes["installment_paid"] = float(grams(cumulative))
        if cumulative >= units(loan["minimum_payment"]):
            changes.update(last_qualifying_payment=stamp,installment_paid=0)
    elif changes.get("status") in ("active","paid"):
        changes.update(last_qualifying_payment=stamp,installment_paid=0)
    result = await db.credits.update_one({"id":cid,"status":loan["status"],"remaining":loan["remaining"]},
                                         {"$set":changes})
    if not result.matched_count:
        raise HTTPException(409,"loan_state_changed")
    breakdown = {"principal":float(grams(principal)), "interest":float(grams(interest)),
                 "penalty":float(grams(penalty)), "source":channel, "funding_account":origin}
    await db.transactions.insert_one({"_id":op,"id":op,"type":"credit_payment","tx_type":"credit_payment",
        "user_id":uid,"amount_ton":-float(grams(n)), "credit_id":cid,"details":breakdown,
        "status":"completed","created_at":stamp})
    # Principal is a balance-sheet movement, not fee income.
    if principal and not bank:
        await ledger.record(db,"credit_principal",float(grams(principal)),user_id=uid,ref=cid,breakdown=breakdown,
                            operation_id=op)
    await ledger.record(db,"credit_interest",float(grams(penalty + (0 if bank else interest))),
                        user_id=uid,ref=cid,breakdown=breakdown,operation_id=op)
    return {"status":"paid" if not left else "partial","paid_amount":float(grams(n)),"remaining":remaining}
