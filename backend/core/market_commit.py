"""Transactional principal of resource purchases. Post-sale integrations run once after commit."""
from datetime import datetime, timezone
from fastapi import HTTPException
from core import balance, wallet
from core.market_price_reference import read_daily, table_city
from core.money import number
from core.settlement import credit_proceeds, settle

CITY = "CITY_MARKET"


async def mark_bonus(db, uid, resource, amount):
    # A mixed lot is indivisible for the City. Keep the restriction through listing edits and cancellations.
    if resource.startswith("$") or "." in resource:
        raise HTTPException(409, "invalid_resource")
    await db.users.update_one({"id": uid}, {"$inc": {"bonus_buyback." + resource: amount}})


async def fund_buyout(db, listing, qty, target, gross):
    from core.money import micros
    field = "bonus_buyback." + listing["resource_type"]
    seller = await db.users.find_one({"id": listing["seller_id"]}, {"bonus_buyback": 1})
    if not seller:
        raise HTTPException(409, "seller_missing")
    blocked = int((seller.get("bonus_buyback") or {}).get(listing["resource_type"], 0))
    if blocked > 0:
        await db.users.update_one({"_id": seller["_id"]}, {"$inc": {field: -min(blocked, qty)}})
        return "bonus"
    if target == "real":
        # A spending limit is not funding. Require an actual wallet allocation.
        async def reserve(command):
            await command.move("real", "treasury:city", "fees:buyback", micros(gross))
            return {"gross": gross}
        op = wallet.key("city_sale", listing["id"], listing["amount"])
        await wallet.execute(db, op, "treasury:city", "city_buyback", listing["id"],
                             {"units": qty, "gross": gross}, reserve)
    return target


async def reference(db, resource):
    prices = (await read_daily(db) or {}).get("prices") or {}
    anchor = (prices.get(resource) or {}).get("price_city") or (await table_city(db)).get(resource)
    if not anchor:
        raise HTTPException(422, "Нет ориентира цены. Передайте товар на проверку через поддержку.")
    return number(anchor) / 1000


def allowed(price, anchor):
    try:
        value = number(price)
        return value > 0 and value * 3 >= anchor and value <= 3 * anchor
    except ValueError:
        return False


async def validate_price(db, resource, price):
    anchor = await reference(db, resource)
    if not allowed(price, anchor):
        raise HTTPException(422, f"Цена вне диапазона. Ориентир {float(anchor * 1000):g} CITY за единицу. "
                                 "Для нестандартного лота обратитесь в поддержку.")


async def list_stock(db, listing, max_listings):
    user, qty, res = listing["seller_id"], listing["amount"], listing["resource_type"]
    if type(qty) is not int or qty <= 0 or "." in res or res.startswith("$"):
        raise HTTPException(422, "invalid_listing")
    field = "resources." + res

    async def work(session):
        if await db.market_listings.count_documents({"seller_id": user, "status": "active"},
                                                    session=session) >= max_listings:
            raise HTTPException(409, "listing_limit")
        debit = await db.users.update_one({"id": user, field: {"$gte": qty}}, {"$inc": {field: -qty}}, session=session)
        if not debit.modified_count:
            raise HTTPException(409, "RESOURCE_UNAVAILABLE")
        await db.market_listings.insert_one(dict(listing), session=session)
        await db.resource_transactions.insert_one({"_id": "list:" + listing["id"], "user_id": user,
            "type": "market_list", "listing_id": listing["id"], "resource_type": res, "amount": -qty,
            "created_at": listing["created_at"]}, session=session)
    await wallet.transact(db, work)


def operation(user, request_id):
    return wallet.key("resource_buy", user, wallet.identifier(request_id))


async def previous(db, op, lid, qty, session=None):
    row = await db.transactions.find_one({"_id": op}, session=session)
    if not row:
        return None
    if row["listing_id"] != lid or row["resource_amount"] != qty:
        raise HTTPException(409, "operation_id_conflict")
    return row["buyer_receipt"]


def receipt(lot, uid, address, qty, gross, paid, split, op):
    return {"id": op, "tx_type": "market_purchase", "from_address": address or uid,
            "to_address": lot["seller_id"], "buyer_id": uid, "seller_id": lot["seller_id"],
            "amount_ton": gross, "tax": split.fee, "paid_real": paid["from_real"],
            "paid_bonus": paid["from_bonus"], "seller_real": split.real, "seller_bonus": split.bonus,
            "tax_real": split.real_fee, "tax_bonus": split.bonus_fee, "rounding": split.rounding,
            "seller_paid_to": split.paid_to, "converted_real": split.converted_real,
            "resource_type": lot["resource_type"], "resource_amount": qty, "listing_id": lot["id"],
            "status": "completed", "created_at": datetime.now(timezone.utc).isoformat()}


async def purchase(db, op, lot, buyer, qty, gross, net, bonus_only, season_data):
    lid, uid, seller = lot["id"], buyer["id"], lot["seller_id"]
    res = lot["resource_type"]
    if seller == uid or not seller or "." in res or res.startswith("$") or qty <= 0:
        raise HTTPException(409, "invalid_sale")
    if abs(number(gross) - number(lot["price_per_unit"]) * qty) > number("0.000000001") or not 0 <= number(net) <= number(gross):
        raise HTTPException(409, "price_changed")

    async def work(session):
        existing = await previous(db, op, lid, qty, session)
        if existing:
            return existing, None, None
        match = {"id": lid, "seller_id": seller, "status": "active", "resource_type": res,
                 "price_per_unit": lot["price_per_unit"], "amount": {"$gte": qty}}
        before = await db.market_listings.find_one_and_update(match, {"$inc": {"amount": -qty}}, session=session)
        if not before:
            raise HTTPException(409, "RESOURCE_UNAVAILABLE")
        left = before["amount"] - qty
        changes = {"total_price": round(left * lot["price_per_unit"], 9)}
        if not left:
            changes.update(status="sold", sold_at=datetime.now(timezone.utc).isoformat())
        await db.market_listings.update_one({"_id": before["_id"]}, {"$set": changes}, session=session)
        # Revalidate stock in the user's document on each retry, including concurrent warehouse receipts.
        fresh = await db.users.find_one({"id": uid}, session=session)
        if not fresh or fresh.get("resources") != buyer.get("resources"):
            raise HTTPException(409, "warehouse_changed")
        paid = await balance.debit_user_split(db, {"id": uid}, gross, session=session,
                                              extra_update={"$inc": {"resources." + res: qty}})
        if not paid.get("ok"):
            raise HTTPException(409, "insufficient_available_balance")
        split = settle(paid, net, bonus_only=bonus_only)
        if seller not in (CITY, "BOT_ADMIN") and split.proceeds:
            if not await credit_proceeds(db, {"id": seller}, split, session=session):
                raise HTTPException(409, "seller_missing")
        tx = receipt(lot, uid, buyer.get("wallet_address"), qty, gross, paid, split, op)
        if paid["from_real"] and season_data:
            tx["season_trade"] = season_data
        result = {"status": "purchased", "operation_id": op, "amount": qty, "resource_type": res,
                  "paid_from_real": paid["from_real"], "paid_from_bonus": paid["from_bonus"],
                  "new_balance": paid["balance_ton"], "new_bonus_balance": paid["bonus_balance"],
                  "total_paid": gross, "seller_received": split.proceeds, "tax": split.fee,
                  "post_sale": "pending"}
        await db.transactions.insert_one({**tx, "_id": op, "buyer_receipt": result}, session=session)
        await db.resource_transactions.insert_one({"_id": op, "type": "market_purchase", "user_id": uid,
            "listing_id": lid, "resource_type": res, "amount": qty, "created_at": tx["created_at"]}, session=session)
        return result, paid, split
    try:
        return await wallet.transact(db, work)
    except HTTPException as error:
        # A concurrent first write can create the receipts collection during our snapshot.
        if error.status_code == 409:
            committed = await previous(db, op, lid, qty)
            if committed:
                return committed, None, None
        raise
