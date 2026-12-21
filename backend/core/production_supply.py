"""Minute supply agreements. A delivery and its payment share one command."""
from __future__ import annotations

import logging
from decimal import ROUND_CEILING, Decimal

from fastapi import HTTPException

import business_config as bc
from core import production as p, production_batch as batch, wallet, warehouse
from core.dtutils import to_aware
from core.money import grams
from core.production_tick import fence

logger = logging.getLogger(__name__)

# The seller's tax rate with his buffs, kept for a minute: deliveries run every minute and the buff lookup is
# several queries; a buff that starts or ends counts from the next minute.
_RATE_CACHE: dict = {}
_RATE_TTL_S = 60


async def _seller_rate(db, seller_id, resource, session):
    import time
    from core.tax import resource_sale_tax_rate, seller_fee_rate
    key, now = (id(db), seller_id, resource), time.monotonic()
    hit = _RATE_CACHE.get(key)
    if hit and now - hit[1] < _RATE_TTL_S:
        return hit[0]
    if len(_RATE_CACHE) > 10_000:
        _RATE_CACHE.clear()
    rate = await seller_fee_rate(db, seller_id, await resource_sale_tax_rate(db, resource, session=session))
    _RATE_CACHE[key] = (rate, now)
    return rate


async def _pay_seller(db, cmd, sc, buyer, seller, resource, paid):
    """The buyer's real payment for one delivery (`paid`, micro-GRAM), by the rules of every other sale:
    • the sale tax of the resource's tier with the seller's tax buffs (core.tax) goes to the platform
      (`fees:supply_tax`, ledger `market_tax`) — only on contracts offered after the tax was introduced
      (`sale_tax: True`): a contract a seller agreed to without it keeps its terms;
    • owner's rule: a seller with no business or a level-0 one gets the net on the BONUS balance, and the buyer's
      real goes to the City treasury (`bonus_settlement_real`, the same entry as market and tender sales);
    • a level 1+ seller gets the net in real money (the buyer pays a supply contract with real only).
    Returns the seller's net (micro-GRAM)."""
    import ledger
    import zero_business as zb
    from core.settlement import PLATFORM_ACCOUNT
    session = cmd.session
    fee = 0
    if sc.get("sale_tax"):
        rate = await _seller_rate(db, seller["id"], resource, session)
        fee = min(paid, int((Decimal(paid) * Decimal(str(rate))).to_integral_value(rounding=ROUND_CEILING)))
    net = paid - fee
    buyer_acc = wallet.user(buyer["id"])
    seller_ids = zb.user_identifiers(seller)
    if net and await zb.seller_paid_in_bonus(db, seller_ids):
        await cmd.move("real", buyer_acc, PLATFORM_ACCOUNT, net)
        await db.users.update_one({"id": seller["id"], "bonus_balance": None}, {"$set": {"bonus_balance": 0}},
                                  session=session)
        await db.users.update_one({"id": seller["id"]}, {"$inc": {"bonus_balance": float(grams(net))}}, session=session)
        await zb.note_lease_bonus(db, seller_ids, float(grams(net)), session=session)
        await ledger.record(db, "bonus_settlement_real", float(grams(net)), user_id=buyer["id"],
                            ref=f"{cmd.id}:bonus_settlement_real", operation_id=cmd.id, session=session,
                            note=f"supply {sc['id']}", breakdown={"account": PLATFORM_ACCOUNT, "contract_id": sc["id"]})
    elif net:
        await cmd.move("real", buyer_acc, wallet.user(seller["id"]), net)
    if fee:
        await cmd.move("real", buyer_acc, "fees:supply_tax", fee)
        await ledger.record(db, "market_tax", float(grams(fee)), user_id=seller["id"], ref=f"{cmd.id}:supply_tax",
                            operation_id=cmd.id, session=session, note=f"supply {sc['id']}")
    return net


async def _deliver(db, row_id, run, cfg, cmd):
    session = cmd.session
    sc = await db.supply_contracts.find_one({"_id": row_id, "status": "active"}, session=session)
    if not sc or (sc.get("delivery_period") or -1) >= run["_id"]:
        return {"status": "skipped"}
    now = to_aware(run["as_of"])
    period = run["_id"]

    async def record(status, fields=None):
        result = await db.supply_contracts.update_one(
            {"_id": row_id, "status": "active", "delivery_period": sc.get("delivery_period")},
            {"$set": {"delivery_period": period, **(fields or {})}}, session=session)
        if result.matched_count != 1:
            raise batch.SnapshotConflict("supply_state_conflict")
        return {"status": status}

    if sc.get("expires_at") and (to_aware(sc["expires_at"]) or now) <= now:
        return await record("expired", {"status": "completed", "completed_at": run["as_of"]})
    if sc.get("accepted_at") and (to_aware(sc["accepted_at"]) or now) > now:
        return {"status": "not_started"}
    key = sc.get("resource_type")
    ids = [sc.get("buyer_id"), sc.get("seller_id")]
    if not all(ids) or ids[0] == ids[1] or key not in bc.RESOURCE_TYPES or key.endswith("_tutorial"):
        return await record("invalid_contract")
    people = batch.identity_map([u async for u in db.users.find(
        batch.identity_query(ids), batch.USER_FIELDS, session=session)])
    buyer, seller = (people.get(k) for k in ids)
    if (not buyer or not seller or buyer["id"] == seller["id"] or any(
            u.get("tutorial_active") or u.get("tutorial_status") == "in_progress" for u in (buyer, seller))):
        return await record("unavailable")
    if sc.get("seller_business_id"):
        source = await db.businesses.find_one({"id": sc["seller_business_id"]},
                                              {"_id": 0, "level": 1, "is_zero_business": 1}, session=session)
        if source and (source.get("is_zero_business") or source.get("level") == 0):
            # contracts made before free leases were barred from supply: stop them, nothing is delivered
            return await record("zero_business", {"status": "cancelled", "cancelled_by": "system",
                                                  "cancelled_at": run["as_of"]})
    rate = p.decimal(sc["price_per_10"])
    daily = p.decimal(sc["amount_per_day"])
    if rate <= 0 or daily <= 0:
        return await record("invalid_price")
    # Keep sub-micro quantities until there is at least one payable
    # microGRAM. No resource changes hands in a zero-payment interval.
    scheduled = int(daily * p.MICRO) + int(sc.get("supply_carry", 0))
    scheduled_units, fraction = divmod(scheduled, 1440)
    if scheduled_units <= 0 or scheduled_units * rate < 10_000:
        return await record("accruing", {"supply_carry": scheduled})
    seller_before = dict(seller.get("resources") or {})
    if p.available(seller_before, key) < scheduled_units:
        days = list(sc.get("violation_days") or [])
        day = now.date().isoformat()
        if day not in days:
            days.append(day)
        changes = {"violation_days": days, "supply_carry": fraction}
        if len(days) >= 3:
            changes.update(status="cancelled", cancelled_by="system", cancelled_at=run["as_of"])
        return await record("shortage", changes)
    _, _, _, caps = await batch._load_businesses(db, [buyer], cfg, now, session)
    listed = await batch.listed_weights(db, [buyer], session)
    buyer_before = dict(buyer.get("resources") or {})
    stock = buyer.setdefault("resources", {})
    slots = max(0, caps[buyer["id"]] - warehouse.used_by_resources(stock) - listed[buyer["id"]])
    weight = bc.get_warehouse_weight(key)
    units = min(scheduled_units, slots * p.MICRO // weight)
    if (p.available(stock, key) % p.MICRO + units) // p.MICRO * weight > slots:
        units = max(0, (slots // weight + 1) * p.MICRO - 1 - p.available(stock, key) % p.MICRO)
    cost = Decimal(units) * rate / 10_000 + p.decimal(sc.get("supply_cost_carry", "0"))
    if not units or int(cost) <= 0:
        return await record("storage_full")
    paid = int(cost)
    net = await _pay_seller(db, cmd, sc, buyer, seller, key, paid)
    p.move(stock, key, units)
    p.move(seller["resources"], key, -units)
    await batch.write_batch(db.users, [
        batch.inventory_update(seller, seller_before), batch.inventory_update(buyer, buyer_before),
    ], session)
    qty = float(p.amount(units))
    city = float(grams(paid) * 1000)
    await record("delivered", {
        "supply_carry": fraction, "supply_cost_carry": str(cost - paid),
        "total_paid_city": float(p.decimal(sc.get("total_paid_city", 0)) + grams(paid) * 1000),
        "total_delivered": float(p.decimal(sc.get("total_delivered", 0)) + p.amount(units)),
    })
    await db.resource_transactions.insert_one({
        "_id": cmd.id, "type": "supply", "period_id": period, "contract_id": sc["id"],
        "buyer_id": buyer["id"], "seller_id": seller["id"], "resource": key,
        "amount_micro": units, "paid_micro": paid, "seller_net_micro": net, "created_at": run["as_of"],
    }, session=session)
    hour = now.replace(minute=0, second=0, microsecond=0).isoformat()
    trade = f"supply-{sc['id']}-{hour}"
    await db.market_trades.update_one(
        {"id": trade},
        {"$inc": {"units": qty, "total_city": city}, "$set": {"ts": run["as_of"]},
         "$setOnInsert": {"id": trade, "resource": key, "tier": bc.RESOURCE_TYPES[key]["tier"],
                          "source": "supply", "buyer_id": buyer["id"], "seller_id": seller["id"],
                          "buyer_name": sc.get("buyer_username") or "", "seller_name": sc.get("seller_username") or "",
                          "linked": False, "ref": sc["id"], "hour": hour}}, upsert=True, session=session)
    return {"status": "delivered", "amount_micro": units, "paid_micro": paid}


async def supply_tick(db, run, cfg, token):
    query = {"status": "active", "$or": [
        {"delivery_period": None}, {"delivery_period": {"$lt": run["_id"]}}]}
    rows = db.supply_contracts.find(query, {"id": 1}).sort("id", 1).batch_size(batch.BATCH)
    async for sc in rows:
        async def deliver(cmd):
            result = await _deliver(db, sc["_id"], run, cfg, cmd)
            await fence(db, token, cmd.session)
            return result
        try:
            op = wallet.key("supply", sc["id"], run["_id"])
            await wallet.execute(db, op, "economic_tick", "supply_contract", sc["id"], [run["_id"]], deliver)
        except HTTPException as exc:
            if exc.status_code != 409 or exc.detail != "insufficient_available_balance":
                raise
            # A missed payment is not a seller violation.
            logger.info("Supply delivery skipped: insufficient available balance")
