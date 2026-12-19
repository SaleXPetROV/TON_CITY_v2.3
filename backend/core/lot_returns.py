"""One reversal of remaining player inventory across all cancellation paths."""
from uuid import uuid4

from fastapi import HTTPException

from business_config import RESOURCE_TYPES
from core import wallet
from core.money import number


async def cancel(db, lid, actor, *, reason=None, business=None, expected=None):
    """Only trusted admin routes pass a reason. No blank identity or first-match fallback."""
    from market_maker import CITY_MARKET_ID
    op = wallet.key("market-return", lid)
    token = uuid4().hex

    async def apply(cmd):
        rows = await db.market_listings.find({"id": lid}, session=cmd.session).limit(2).to_list(2)
        if not rows:
            raise HTTPException(404, "Listing not found")
        if len(rows) != 1 or rows[0].get("status") != "active":
            raise HTTPException(409, "listing_not_active")
        lot = rows[0]
        if business and lot.get("attributed_business_id") != business:
            raise HTTPException(409, "business_changed")
        sid = lot.get("seller_id") or lot.get("seller_user_id")
        if sid in (CITY_MARKET_ID, "BOT_ADMIN") or lot.get("is_city_market"):
            raise HTTPException(409, "system_inventory")
        if isinstance(sid, str) and sid.strip():
            owner = {"$or": [{"id": sid}, {"wallet_address": sid}]}
        elif isinstance(lot.get("seller_email"), str) and lot["seller_email"].strip():
            owner = {"email": lot["seller_email"]}
        else:
            raise HTTPException(409, "seller_missing")
        users = await db.users.find(owner, {"id": 1}, session=cmd.session).limit(2).to_list(2)
        if len(users) != 1 or not users[0].get("id"):
            raise HTTPException(409, "seller_ambiguous")
        seller = users[0]
        if reason is None and seller["id"] != actor:
            raise HTTPException(403, "Not your listing")
        resource = lot.get("resource_type")
        try:
            qty = number(lot.get("amount"))
        except ValueError as exc:
            raise HTTPException(409, "invalid_stock") from exc
        if not qty or int(qty) != qty or resource not in RESOURCE_TYPES or (expected is not None and qty != expected):
            raise HTTPException(409, "stock_changed")
        qty = int(qty)
        updated = await db.market_listings.update_one(
            {"_id": lot["_id"], "status": "active", "amount": lot["amount"]},
            {"$set": {"status": "cancelling", "return_operation": op}}, session=cmd.session)
        if not updated.modified_count:
            raise HTTPException(409, "listing_changed")
        credited = await db.users.update_one({"_id": seller["_id"]},
            {"$inc": {"resources."+resource: qty}}, session=cmd.session)
        if not credited.modified_count:
            raise HTTPException(409, "return_failed")
        now = cmd.common["created_at"]
        await db.resource_transactions.insert_one({
            **cmd.common, "_id": op, "id": op, "operation_id": op, "user_id": seller["id"],
            "resource_type": resource, "amount": qty, "listing_id": lid, "type": "market_return",
        }, session=cmd.session)
        if reason:
            await db.admin_logs.insert_one({"action": "market_listing_removed", "operation_id": op,
                "listing_id": lid, "resource_type": resource, "amount_returned": qty, "seller_id": seller["id"],
                "admin": actor, "reason": reason, "timestamp": now}, session=cmd.session)
        closed = await db.market_listings.update_one({"_id": lot["_id"], "status": "cancelling", "return_operation": op},
            {"$set": {"status": "cancelled", "cancelled_at": now, "cancelled_by": actor,
                      "cancelled_reason": reason or "seller", "amount_returned": qty, "amount": 0}}, session=cmd.session)
        if not closed.modified_count:
            raise HTTPException(409, "listing_changed")
        return {"amount": qty, "resource": resource, "seller_id": seller["id"], "attempt": token}

    result = await wallet.execute(db, op, wallet.user(actor), "market-return", lid,
                                  [reason, business, expected], apply)
    return result, result["attempt"] == token
