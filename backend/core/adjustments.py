"""Balance and warehouse corrections by the admin. A ticket identifies one immutable change, even after a lost response.

One admin is enough (owner's decision, 1 Jan 2027): the change is applied at once, guarded by the finance role, 2FA, a
reason and the journal. ADMIN_TWO_PERSON=1 brings back the second admin. Founder Pass payouts always need two.

Money given this way comes from ISSUE, an account that may go below zero: its balance with a minus sign is exactly how
much the administration has put into the game by hand, so both sides of every posting still add up."""
import os
from decimal import Decimal
from fastapi import HTTPException
from business_config import RESOURCE_TYPES
from core import atomic, deposits, wallet
from core.money import micros, number


ISSUE = "issue:admin"


def two_person(kind="admin_adjustment"):
    return kind=="founder_payout" or os.getenv("ADMIN_TWO_PERSON","").strip().lower() in ("1","true","yes")


def validate(asset, delta, reason, ticket, kind="admin_adjustment"):
    if not isinstance(reason,str) or not 8 <= len(reason.strip()) <= 300:
        raise HTTPException(422,"reason_required")
    wallet.identifier(ticket,80)
    if not isinstance(asset,str) or asset not in ("real","bonus") and asset not in RESOURCE_TYPES:
        raise HTTPException(422,"unknown_asset")
    try:
        n = Decimal(str(delta))
        if not n.is_finite() or not n or abs(n)>1000000:
            raise ValueError()
        if asset in ("real","bonus"):
            if kind != "manual_deposit_reconciliation":       # a payment has the 9 decimals of the chain
                micros(abs(n))
            return float(n)
        if int(n)!=n:
            raise ValueError()
        return int(n)
    except (ValueError, ArithmeticError):
        raise HTTPException(422,"invalid_delta")


async def propose(db, actor, target, payload, kind="admin_adjustment", reference=None):
    if not target or actor == target:
        raise HTTPException(403,"self_adjustment")
    ticket, asset, reason = (payload.get(k) for k in ("ticket","asset","reason"))
    delta = validate(asset,payload.get("delta"),reason,ticket,kind)
    key = wallet.key("adjustment",ticket)
    spec = dict(ticket=ticket,operator=actor,target=target,asset=asset,delta=delta,
                reason=reason.strip(),kind=kind,reference=reference)
    user = await db.users.find_one({"id":target},{"balance_ton":1,"bonus_balance":1,"resources":1})
    if not user:
        raise HTTPException(404,"player_missing")
    before = value(user,asset)
    old = await db.admin_adjustments.find_one_and_update({"_id":key},
        {"$setOnInsert":{**spec,"status":"pending","created_at":wallet.utc(),"preview":before}},
        upsert=True,return_document=True)
    if any(old.get(k)!=v for k,v in spec.items()):
        raise HTTPException(409,"ticket_conflict")
    return {"id":key,"status":old["status"],"before":old["preview"],"delta":delta,
            "after":round(old["preview"]+delta,6)}


def value(user,asset):
    field = {"real":"balance_ton","bonus":"bonus_balance"}.get(asset)
    return (user.get(field) if field else (user.get("resources") or {}).get(asset)) or 0


async def approve(db, actor, key):
    async def work(store):
        spec = await store.admin_adjustments.find_one({"_id":key})
        if not spec:
            raise HTTPException(404,"ticket_missing")
        target,asset,delta = spec["target"],spec["asset"],spec["delta"]
        if actor==target:
            raise HTTPException(403,"self_adjustment")
        if actor==spec["operator"] and two_person(spec["kind"]):
            raise HTTPException(403,"second_admin_required")
        if spec["status"]=="completed":
            return spec["receipt"]
        changed = await store.admin_adjustments.update_one({"_id":key,"status":"pending"},
            {"$set":{"status":"applying","approver":actor}})
        if not changed.modified_count:
            raise HTTPException(409,"ticket_closed")
        user = await store.users.find_one({"id":target})
        if not user:
            raise HTTPException(404,"player_missing")
        prior = value(user,asset)
        stamp = wallet.utc()
        detail = {k:spec[k] for k in ("ticket","operator","reason","kind","reference")}
        detail.update(approver=actor, operation_id=key, user_id=target, asset=asset, delta=delta,
                      before=prior, after=round(prior+delta,6), created_at=stamp, status="completed")
        kind = spec["kind"]
        if kind=="manual_deposit_reconciliation":
            ref = spec["reference"]
            event = await store.chain_events.find_one({"_id":ref["event"], "state":"confirmed",
                "tx_hash":ref["hash"],"user_id":target,"nano":round(delta*1e9)})
            if not event or not event.get("confirmed_height"):
                raise HTTPException(409,"unverified_deposit")
            review = dict(operator=spec["operator"],approver=actor,hash=ref["hash"],ticket=spec["ticket"],reason=spec["reason"])
            if not await deposits.credit(store,ref["event"],review):
                raise HTTPException(409,"deposit_processed")
        elif asset in ("real","bonus"):
            fund = "pool:founder" if kind=="founder_payout" else "pool:adjustments" if two_person() else ISSUE
            if kind=="founder_payout":
                await founder(store, detail)
            src,dst = fund,wallet.user(target)
            if delta < 0:
                src,dst = dst,src
            await wallet.transfer(store,key,asset,src,dst,abs(delta),kind,spec["ticket"])
            await store.transactions.insert_one({**detail,"_id":key,"id":key,"type":kind,"tx_type":kind,
                "description":"Выплата Founder Pass от администрации" if kind=="founder_payout" else spec["reason"],
                "amount_ton":delta,"from_address":"Администрация","holding_id":spec["reference"]})
            await store.platform_ledger.insert_one({**detail,"_id":key,"id":key,"ref":key,"dir":"out" if delta>0 else "in",
                "ton":abs(delta),"real_ton":abs(delta) if asset=="real" else 0,"day":stamp[:10],"external":False})
        else:
            field="resources."+asset
            guard={"_id":user["_id"]}
            if delta<0:
                guard[field]={"$gte":-delta}
            if not (await store.users.update_one(guard,{"$inc":{field:delta}})).modified_count:
                raise HTTPException(409,"insufficient_stock")
            await store.resource_transactions.insert_one({**detail,"_id":key,"id":key,"type":kind,
                                                          "amount":delta,"resource_type":asset})
        await store.admin_logs.insert_one({**detail,"_id":key,"action":kind,"timestamp":stamp})
        await store.admin_adjustments.update_one({"_id":key},{"$set":{"status":"completed","receipt":detail}})
        return detail
    return await atomic.run(db,work)


async def apply(db, actor, target, payload, kind="admin_adjustment", reference=None):
    """The admin's button: register the change and, when one admin is enough, carry it out in the same request.
    A repeated request with the same ticket returns the receipt of the first one."""
    row = await propose(db, actor, target, payload, kind, reference)
    if two_person(kind):
        return row
    try:
        receipt = await approve(db, actor, row["id"])
    except HTTPException as exc:
        # refused (not enough money, for example): nothing was applied, so no request may stay behind that could be
        # approved later by accident. A failure of the server (5xx) keeps it: the same ticket can be sent again.
        if exc.status_code < 500:
            await db.admin_adjustments.delete_one({"_id":row["id"],"status":"pending","operator":actor})
        raise
    return {"id":row["id"],"status":"completed",**{k:receipt[k] for k in ("before","delta","after")}}


async def founder(store, detail):
    h = await store.founder_pass_holdings.find_one({"id":detail["reference"],"user_id":detail["user_id"],
                                                  "status":{"$in":["active","completed"]}})
    if not h:
        raise HTTPException(409,"holding_unavailable")
    amount = detail["delta"]
    paid = round((h.get("paid_total") or 0)+amount,6)
    cap = float(h.get("max_payout") or 0)
    if not 0 <= paid <= cap:
        raise HTTPException(409,"founder_limit")
    from founder_pass import check_payout           # L8: only the published profit share, never a free amount
    await check_payout(store, h, amount)
    await store.founder_pass_holdings.update_one({"_id":h["_id"]},
        {"$set":{"paid_total":paid,"status":"completed" if paid==cap else "active","updated_at":detail["created_at"]},
         "$push":{"payouts":{"amount":amount,"by":detail["approver"],"tx_id":detail["operation_id"],
                             "at":detail["created_at"],"note":detail["reason"]}}})
    await store.users.update_one({"id":detail["user_id"]},{"$inc":{"total_income":amount}})
    from founder_pass import sync_investor
    atomic.later(sync_investor,store,detail["user_id"])
