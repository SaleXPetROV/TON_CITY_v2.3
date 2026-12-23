"""One wallet command per tender contract transition.

The user retains balance_ton. Reservations restrict available real money in
both tender_reserved_micro and the backwards-compatible CITY counter. Only
penalties and cleared deliveries transfer money between wallet accounts.
"""
from __future__ import annotations

import logging

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

from core import wallet
from core.dtutils import to_aware
from core.money import credit, debit, grams, micros, number
from frozen_tenders import DEPOSIT, HOLDING_STATES, checked_reserve, city, deposit, verified_counter

logger = logging.getLogger(__name__)
BUYER_DAYS = 2
SELLER_DAYS = 1
ROLES = ("buyer", "seller")


def daily_micro(amount, price):
    """Price in CITY per item, obligation rounded up once to a microGRAM."""
    try:
        qty = number(amount)
        value = number(price)
        if not qty or qty != qty.to_integral_value() or not value:
            raise ValueError("invalid_tender_terms")
        units = micros(debit(qty * value / 1000))
        city(units * BUYER_DAYS)
        return units
    except ValueError as exc:
        raise HTTPException(422, "invalid_tender_terms") from exc


def daily(contract):
    return daily_micro(contract["daily_amount"], contract["price_per_unit"])


def cash(user):
    try:
        return micros(credit(user.get("balance_ton", 0)))
    except ValueError as exc:
        raise HTTPException(409, "invalid_tender_balance") from exc


def bonus_cash(user):
    """Spendable bonus in whole microGRAMs (rounded down, like the market). An unreadable bonus (negative, text)
    counts as none: the delivery then needs real, and the contract can still go pending and time out."""
    try:
        return micros(credit(user.get("bonus_balance") or 0))
    except ValueError:
        logger.warning("Unreadable bonus_balance for user_id=%s, counted as 0", user.get("id"))
        return 0


def funding(buyer, held, gross):
    """(from_bonus, from_real) for one delivery: bonus first, then real above every tender deposit.
    (None, None) when bonus plus free real does not cover it."""
    from_bonus = min(bonus_cash(buyer), gross)
    from_real = gross - from_bonus
    if from_real > cash(buyer) - held:
        return None, None
    return from_bonus, from_real


def require(result):
    if result.matched_count != 1:
        raise HTTPException(409, "tender_state_conflict")


async def load(db, cid, session, allowed):
    rows = await db.tender_contracts.find({"id": cid}, session=session).limit(2).to_list(2)
    if not rows:
        raise HTTPException(404, "Contract not found")
    if len(rows) != 1 or rows[0].get("status") not in allowed:
        raise HTTPException(409, "tender_state_conflict")
    c = rows[0]
    if not c.get("buyer_id") or not c.get("seller_id") or c["buyer_id"] == c["seller_id"]:
        raise HTTPException(409, "invalid_tender_parties")
    return c


async def parties(db, c, session, *, trading=False):
    users, held = {}, {}
    for role in ROLES:
        uid = c[role + "_id"]
        records = await db.users.find({"id": uid}, session=session).limit(2).to_list(2)
        if len(records) != 1:
            raise HTTPException(409, "invalid_tender_user")
        u = users[role] = records[0]
        if trading and (u.get("tutorial_active") or u.get("tutorial_status") == "in_progress"):
            raise HTTPException(409, "tutorial_active")
        held[role] = await checked_reserve(db, u, session)
    return users, held


async def command(db, scope, cid, actor, payload, callback, *, suffix=None):
    """Distinguish a replay from a new commit without repeating notifications."""
    nonce = uuid4().hex
    operation_id = wallet.key(scope, cid, suffix)

    async def apply(cmd):
        result = await callback(cmd)
        return {**result, "committed_attempt": nonce, "operation_id": cmd.id}

    result = await wallet.execute(db, operation_id, actor, scope, cid, payload, apply)
    return result, result["committed_attempt"] == nonce


async def _adjust(cmd, c, user, previous, delta, role):
    after = previous + delta
    if after < 0:
        raise HTTPException(409, "tender_escrow_inconsistent")
    raw = user.get("frozen_city_for_tenders")
    guard = {"_id": user["_id"], "id": user["id"], "balance_ton": user.get("balance_ton"),
             "frozen_city_for_tenders": raw, "tender_reserved_micro": user.get("tender_reserved_micro")}
    if delta > 0:
        if cash(user) < after:
            raise HTTPException(409, "insufficient_available_balance")
        guard["balance_ton"] = {"$eq": user["balance_ton"], "$gte": float(grams(after))}
    require(await cmd.db.users.update_one(
        guard, {"$set": {"tender_reserved_micro": after, "frozen_city_for_tenders": city(after)},
                "$inc": {"tender_reserve_version": 1}}, session=cmd.session))
    await cmd.db.tender_reserve_journal.insert_one({
        **cmd.common, "_id": wallet.key("tender-hold", cmd.id, role), "operation_id": cmd.id,
        "contract_id": c["id"], "user_id": user["id"], "role": role, "asset": "real",
        "before_micro": previous, "change_micro": delta, "after_micro": after,
    }, session=cmd.session)


def _deposits(buyer, seller):
    return {**{DEPOSIT[role]: city(units) for role, units in zip(ROLES, (buyer, seller))},
            "buyer_escrow_micro": buyer, "seller_escrow_micro": seller}


async def _fill(cmd, contract, change, *, expand=False, removing=False, price=None):
    """Guard the filled quantity and preserve the 72-hour expiry on updates."""
    tender_id = contract.get("tender_id")
    row = await cmd.db.tenders.find_one({"id": tender_id}, session=cmd.session) if tender_id else None
    if not row:
        if removing:
            # Some legacy records no longer have a parent. Do not trap funds.
            await cmd.event("tender_parent_missing", {"contract_id": contract["id"]})
            return
        raise HTTPException(409, "missing_parent_tender")
    if row.get("buyer_id") and row["buyer_id"] != contract["buyer_id"]:
        raise HTTPException(409, "invalid_tender_owner")
    if row.get("resource_type") and row["resource_type"] != contract.get("resource_type"):
        raise HTTPException(409, "invalid_tender_resource")
    if not removing:
        if row.get("status") not in ("OPEN", "FILLED", "EXPIRED"):
            raise HTTPException(409, "tender_not_available")
        if price is not None and row.get("max_price_per_unit") is not None and number(price) > number(row["max_price_per_unit"]):
            raise HTTPException(409, "tender_price_exceeded")
    filled = number(row.get("current_filled_amount") or 0) + change
    needed = number(row["total_amount_needed"])
    if filled < 0 or (filled > needed and not expand and not removing):
        raise HTTPException(409, "tender_fill_conflict")
    needed = max(needed, filled) if expand else needed
    fields = {"current_filled_amount": float(filled), "updated_at": cmd.common["updated_at"]}
    if expand:
        fields["total_amount_needed"] = float(needed)
    if row.get("status") in ("OPEN", "FILLED"):
        fields["status"] = "FILLED" if filled >= needed else "OPEN"
    require(await cmd.db.tenders.update_one(
        {"_id": row["_id"], "current_filled_amount": row.get("current_filled_amount"), "status": row.get("status")},
        {"$set": fields}, session=cmd.session))


async def accept(db, cid, uid):
    async def activate(cmd):
        c = await load(db, cid, cmd.session, ["PROPOSED"])
        if c["buyer_id"] != uid:
            raise HTTPException(403, "Not your contract")
        users, held = await parties(db, c, cmd.session, trading=True)
        amount = daily(c)
        buyer, seller = amount * BUYER_DAYS, amount * SELLER_DAYS
        if cash(users["buyer"]) < held["buyer"] + buyer:
            raise HTTPException(400, "Недостаточно свободных средств для обеспечения тендера")
        guard = {"_id": c["_id"], "status": "PROPOSED"}
        now = cmd.common["created_at"]
        if cash(users["seller"]) < held["seller"] + seller:
            require(await db.tender_contracts.update_one(guard, {"$set": {
                "status": "BROKEN", "broken_by": "seller", "break_reason": "seller_insufficient_escrow",
                "broken_at": now}}, session=cmd.session))
            return {"status": "seller_insufficient_escrow"}
        await _fill(cmd, c, number(c["daily_amount"]), price=c["price_per_unit"])
        require(await db.tender_contracts.update_one(guard, {"$set": {
            "status": "ACTIVE", "accepted_at": now, "next_payout_at": now, "accept_operation_id": cmd.id,
            **_deposits(buyer, seller)}}, session=cmd.session))
        for role, delta in zip(ROLES, (buyer, seller)):
            await _adjust(cmd, c, users[role], held[role], delta, role)
        return {"status": "accepted", "seller_escrow_city": city(seller), "buyer_escrow_city": city(buyer)}

    return await command(db, "tender-accept", cid, wallet.user(uid), [uid], activate)


async def amend(db, cid, aid, uid):
    async def change(cmd):
        c = await load(db, cid, cmd.session, HOLDING_STATES)
        am = c.get("pending_amendment") or {}
        if am.get("id") != aid or am.get("status") != "PENDING":
            raise HTTPException(409, "amendment_closed")
        if {uid, am.get("proposed_by_id")} != {c["buyer_id"], c["seller_id"]}:
            raise HTTPException(403, "invalid_amendment_actor")
        users, held = await parties(db, c, cmd.session, trading=True)
        amount = daily_micro(am["new_daily_amount"], am["new_price_per_unit"])
        buyer, seller = amount * BUYER_DAYS, amount * SELLER_DAYS
        deltas = {role: units - deposit(c, role) for role, units in zip(ROLES, (buyer, seller))}
        for role in ROLES:
            if cash(users[role]) < held[role] + deltas[role]:
                raise HTTPException(400, "Недостаточно свободных средств для изменения условий")
        hours = int(am.get("new_payment_hour", c.get("payment_hour")) or 0)
        if not 0 <= hours <= 23:
            raise HTTPException(409, "invalid_payment_hour")
        now = cmd.common["updated_at"]
        qty = number(am["new_daily_amount"])
        price = number(am["new_price_per_unit"])
        await _fill(cmd, c, qty - number(c["daily_amount"]), expand=True, price=price)
        require(await db.tender_contracts.update_one({
            "_id": c["_id"], "status": c["status"], "pending_amendment.id": aid,
            "pending_amendment.status": "PENDING"}, {"$set": {
                "daily_amount": float(qty), "price_per_unit": float(price), "payment_hour": hours,
                "pending_amendment.status": "ACCEPTED", "pending_amendment.resolved_at": now,
                "pending_amendment.operation_id": cmd.id, **_deposits(buyer, seller)}}, session=cmd.session))
        for role in ROLES:
            await _adjust(cmd, c, users[role], held[role], deltas[role], role)
        return {"status": "accepted", "new_daily_amount": float(qty), "new_price_per_unit": float(price),
                "buyer_change": deltas["buyer"], "seller_change": deltas["seller"]}

    return await command(db, "tender-amend", cid, wallet.user(uid), [uid, aid], change, suffix=aid)


async def platform_fee(cmd, payer, units, kind):
    """One debit, one balanced wallet leg, one entry in legacy revenue reports."""
    if not units:
        return None
    await cmd.move("real", wallet.user(payer), "fees:" + kind, units)
    amount = float(grams(units))
    counter = "tender_penalty_burn_ton" if kind == "tender_penalty" else "tender_tax_ton"
    await cmd.db.admin_stats.update_one(
        {"type": "treasury"}, {"$inc": {counter: amount, "total_tax": amount}}, upsert=True, session=cmd.session)
    when = to_aware(cmd.common["created_at"])
    record_id = wallet.key("tender-ledger", cmd.id, kind)
    entry = {
        "_id": record_id, "id": record_id, "kind": kind, "dir": "in", "ton": amount, "real_ton": amount,
        "user_id": payer, "ref": cmd.reference_id, "note": "", "external": False,
        "day": when.astimezone(timezone(timedelta(hours=3))).date().isoformat(),
        "created_at": when.isoformat(), "operation_id": cmd.id, "asset": "real",
    }
    await cmd.db.platform_ledger.insert_one(dict(entry), session=cmd.session)
    return record_id


async def terminate(db, cid, broken_by, reason, *, actor, mutual_request=None, expected_pending=None,
                    business_id=None):
    """Common CAS for player, mutual, timeout and administrative cancellation."""
    if broken_by not in ("seller", "buyer", "mutual", "admin"):
        raise HTTPException(400, "invalid_termination_type")

    async def release(cmd):
        c = await load(db, cid, cmd.session, HOLDING_STATES)
        request = c.get("break_request") or {}
        if broken_by == "mutual":
            if (request.get("status") != "PENDING" or not mutual_request or request.get("id") != mutual_request
                    or {actor, request.get("requested_by_id")} != {c["buyer_id"], c["seller_id"]}):
                raise HTTPException(409, "mutual_break_request_changed")
        elif broken_by == "admin":
            if not business_id or business_id not in (c.get("seller_business_id"), c.get("buyer_business_id")):
                raise HTTPException(409, "tender_business_changed")
        elif actor != c[broken_by + "_id"]:
            raise HTTPException(403, "Not your contract")
        if expected_pending is not None and (c["status"], c.get("pending_since")) != expected_pending:
            raise HTTPException(409, "pending_tender_changed")
        users, held = await parties(db, c, cmd.session)
        releases = {role: deposit(c, role) for role in ROLES}
        require(await db.tender_contracts.update_one(
            {"_id": c["_id"], "status": c["status"]},
            {"$set": {"status": "BREAKING", "break_operation_id": cmd.id}}, session=cmd.session))
        await _fill(cmd, c, -number(c["daily_amount"]), removing=True)
        for role in ROLES:
            await _adjust(cmd, c, users[role], held[role], -releases[role], role)

        paid = share = debt = 0
        record_id = None
        if broken_by in ROLES:
            payer = c[broken_by + "_id"]
            recipient = c["buyer_id"] if broken_by == "seller" else c["seller_id"]
            due = daily(c)
            free = cash(users[broken_by]) - (held[broken_by] - releases[broken_by])
            paid = min(due, max(0, free))
            share, debt = paid // 2, due - paid
            if share:
                await cmd.move("real", wallet.user(payer), wallet.user(recipient), share)
            record_id = await platform_fee(cmd, payer, paid - share, "tender_penalty")
            if debt:
                await db.users.update_one({"id": payer}, {"$inc": {"tender_debt_ton": float(grams(debt))}},
                                          session=cmd.session)

        now = cmd.common["updated_at"]
        status = "BROKEN_BY_ADMIN" if broken_by == "admin" else "BROKEN"
        fields = {"status": status, "broken_at": now, "broken_by": broken_by, "break_reason": reason,
                  "penalty_paid_micro": paid, "penalty_debt_micro": debt, "partner_share_micro": share,
                  "treasury_share_micro": paid - share, **_deposits(0, 0)}
        if request.get("status") == "PENDING":
            fields.update({"break_request.status": "ACCEPTED" if broken_by == "mutual" else "CANCELLED",
                           "break_request.resolved_at": now})
        if (c.get("pending_amendment") or {}).get("status") == "PENDING":
            fields.update({"pending_amendment.status": "CANCELLED", "pending_amendment.resolved_at": now})
        require(await db.tender_contracts.update_one(
            {"_id": c["_id"], "status": "BREAKING", "break_operation_id": cmd.id},
            {"$set": fields}, session=cmd.session))
        return {"status": "broken", "broken_by": broken_by, "paid_micro": paid, "partner_micro": share,
                "debt_micro": debt, "platform_record": record_id}

    return await command(db, "tender-break", cid, actor, [broken_by, reason, mutual_request], release)


async def cancel_for_business(db, business_id, reason="admin_business_delete"):
    """Release only explicit business-level agreements. Offers hold no money."""
    wallet.identifier(business_id)
    relation = {"$or": [{"seller_business_id": business_id}, {"buyer_business_id": business_id}]}
    count = 0
    fields = {"status": "BROKEN_BY_ADMIN", "broken_at": wallet.utc(), "broken_by": "admin", "break_reason": reason}
    changed = await db.tender_contracts.update_many(
        {**relation, "status": "PROPOSED"}, {"$set": fields})
    count += changed.modified_count
    async for contract in db.tender_contracts.find({**relation, "status": {"$in": HOLDING_STATES}}, {"id": 1}):
        try:
            _, fresh = await terminate(db, contract["id"], "admin", reason,
                                       actor="system:tender", business_id=business_id)
            count += int(fresh)
        except HTTPException as exc:
            if exc.status_code != 409 or await db.tender_contracts.find_one(
                    {"_id": contract["_id"], "status": {"$in": HOLDING_STATES}}):
                raise
    return count


async def clear_delivery(db, expected, now):
    """Charge only spendable real funds. Goods, shipment and next due date commit together."""
    from business_config import RESOURCE_TYPES
    from core import warehouse
    import deliveries
    cid = expected["id"]
    last = expected.get("last_payout_at")
    prior = to_aware(last)
    if last and (not prior or now - prior < timedelta(hours=23, minutes=55)):
        raise HTTPException(409, "tender_not_due")

    async def deliver(cmd):
        c = await load(db, cid, cmd.session, HOLDING_STATES)
        if any(c.get(k) != expected.get(k) for k in (
                "buyer_id", "seller_id", "resource_type", "last_payout_at", "payment_hour",
                "daily_amount", "price_per_unit", "tax_rate")):
            raise HTTPException(409, "tender_terms_changed")
        users, held = await parties(db, c, cmd.session, trading=True)
        buyer, seller = users["buyer"], users["seller"]
        res = c["resource_type"]
        gross = daily(c)
        tax = number(c["tax_rate"])
        if tax > 1 or res not in RESOURCE_TYPES:
            raise HTTPException(409, "invalid_delivery_terms")
        qty = int(number(c["daily_amount"]))
        # Owner's rule 11: a delivery is paid like a market purchase — bonus first, then free real.
        # The buyer's deposit stays real and is never spent here (wallet.move keeps the tender hold).
        from_bonus, from_real = funding(buyer, held["buyer"], gross)
        if from_bonus is None:
            raise HTTPException(409, "tender_funds_changed")
        if await warehouse.room_for(db, buyer, res) < qty:
            raise HTTPException(409, "tender_warehouse_changed")
        from core.settlement import settle, PLATFORM_ACCOUNT
        net_total = grams(gross) * (1-tax)
        allocation = settle({"from_real": grams(from_real), "from_bonus": grams(from_bonus)}, net_total)
        real_net, bonus_net = micros(number(allocation.real)), micros(number(allocation.bonus))
        real_fee, bonus_fee = from_real - real_net, from_bonus - bonus_net
        net, fee = real_net + bonus_net, real_fee + bonus_fee
        require(await db.users.update_one({"_id": seller["_id"], "resources."+res: {"$gte": qty}},
            {"$inc": {"resources."+res: -qty}}, session=cmd.session))
        # Owner's rule (zero_business.seller_paid_in_bonus): a seller without a business or with a level-0 one is
        # paid in bonus; the customer's real goes to the City treasury, posted.
        import zero_business as _zb
        _seller_ids = _zb.user_identifiers(seller)
        to_bonus = await _zb.seller_paid_in_bonus(db, _seller_ids)
        buyer_acc, seller_acc = wallet.user(buyer["id"]), wallet.user(seller["id"])
        if bonus_net:
            await cmd.move("bonus", buyer_acc, seller_acc, bonus_net)
        if real_net and to_bonus:
            import ledger
            await cmd.move("real", buyer_acc, PLATFORM_ACCOUNT, real_net)
            if seller.get("bonus_balance") is None:
                await db.users.update_one({"_id": seller["_id"], "bonus_balance": None}, {"$set": {"bonus_balance": 0}},
                                          session=cmd.session)
            require(await db.users.update_one({"_id": seller["_id"]},
                                              {"$inc": {"bonus_balance": float(grams(real_net))}}, session=cmd.session))
            await ledger.record(db, "bonus_settlement_real", float(grams(real_net)), user_id=buyer["id"],
                                ref=f"{cmd.id}:bonus_settlement_real", operation_id=cmd.id, session=cmd.session,
                                note=f"tender {cid}", breakdown={"account": PLATFORM_ACCOUNT, "contract_id": cid})
        elif real_net:
            await cmd.move("real", buyer_acc, seller_acc, real_net)
        if to_bonus and net:
            await _zb.note_lease_bonus(db, _seller_ids, float(grams(net)), session=cmd.session)
        await platform_fee(cmd, buyer["id"], real_fee, "tender_tax")
        if bonus_fee:            # the tax on the bonus part is burnt, as on the market
            await cmd.move("bonus", buyer_acc, "fees:tender_tax_bonus", bonus_fee)
        paid_to = "bonus" if to_bonus or not real_net else ("mixed" if bonus_net else "real")
        shipment = await deliveries.dispatch(db, c, qty, now, session=cmd.session, notify=False)
        if not shipment:
            require(await db.users.update_one({"_id": buyer["_id"]}, {"$inc": {"resources."+res: qty}},
                                              session=cmd.session))
        fields = {"status": "ACTIVE", "pending_since": None, "funds_gap": None, "last_payout_at": now.isoformat(),
                  "last_payment_id": cmd.id, "next_payout_at": (now+timedelta(days=1)).isoformat()}
        if shipment:
            fields["last_shipment_id"] = shipment["id"]
        require(await db.tender_contracts.update_one(
            {"_id": c["_id"], "status": c["status"], "last_payout_at": last}, {"$set": fields,
             "$inc": {"ticks_completed": 1, "total_paid_city": city(gross), "total_delivered_units": qty}},
            session=cmd.session))
        for role, units, direction in (("buyer", gross, -1), ("seller", net, 1)):
            tid = wallet.key("tender-payment", cmd.id, role)
            amount = direction * float(grams(units))
            await db.transactions.insert_one({
                "_id": tid, "id": tid, "operation_id": cmd.id, "contract_id": cid,
                "type": "contract_payment_out" if role == "buyer" else "contract_payment_in",
                "user_id": users[role]["id"], "resource_type": res, "resource_amount": qty,
                "amount_ton": amount, "amount": amount, "amount_city": direction * city(units),
                "gross_city": city(gross), "tax_city": city(fee), "net_city": city(net),
                "tier": c.get("tier"), "buyer_id": buyer["id"], "seller_id": seller["id"],
                "buyer_username": c.get("buyer_username"), "seller_username": c.get("seller_username"),
                "created_at": now.isoformat(), "status": "completed",
                "from_bonus": float(grams(from_bonus)), "from_real": float(grams(from_real)),
                **({"tax": float(grams(fee)), "seller_paid_to": paid_to} if role == "seller" else {}),
            }, session=cmd.session)
        return {"gross_city": city(gross), "net_city": city(net), "shipment_id": (shipment or {}).get("id"),
                "seller_paid_to": paid_to}

    return await command(db, "tender-delivery", cid, "system:tender", [cid, str(last)], deliver, suffix=str(last))
