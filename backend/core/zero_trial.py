"""One private non-monetary practice batch, usable only by its T1 business."""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

import business_config as bc
from core import wallet
from core.business_rules import shift_is_active
from core.dtutils import to_aware
from ton_island import CITY_BUSINESSES
import zero_business as zb
from zero_lease import compute_expires_at


def _conflict(code="zero_trial_unavailable"):
    return HTTPException(409, detail={"code": code})


async def trial_requested(db, user, ids, business_type, mode):
    """Old clients assumed a free first business. Never silently bill them."""
    if mode not in (None, "paid", "trial"):
        raise HTTPException(400, detail={"code": "invalid_purchase_mode"})
    if mode == "paid":
        return False
    if business_type and await zb.can_stake_zero(db, user, ids, business_type):
        return True
    if mode == "trial":
        raise _conflict()
    if business_type and not user.get("has_graduated_zero") and not await zb.count_real_businesses(db, ids):
        raise _conflict("paid_purchase_confirmation_required")
    return False


async def claim(db, user_id, plot, business_type, price, register_listing, *, owned=False):
    """Both map routes commit account, plot, business, listing and receipt atomically."""
    cfg = CITY_BUSINESSES.get(business_type) or bc.BUSINESSES.get(business_type)
    if not cfg or cfg.get("tier") != 1 or not zb.is_trial_type(business_type) or not price or price <= 0:
        raise _conflict()
    bid = str(uuid4())
    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    grant_id = wallet.key("zero-trial", user_id)
    location = {"island_id": "ton_island", "x": plot["x"], "y": plot["y"]}
    expires = compute_expires_at(now)

    async def reserve(session):
        user = await db.users.find_one({"id": user_id}, {"_id": 0}, session=session)
        if not await zb.can_stake_zero(db, user, {user_id}, business_type, session=session):
            raise _conflict()
        ids = [v for v in (user_id, user.get("wallet_address"), user.get("email")) if v]
        search = {**location, "archived": {"$ne": True}}
        if owned:
            search.update(id=plot["id"], owner={"$in": ids}, is_empty=True, business=None, business_id=None,
                          on_sale={"$ne": True}, listing_id=None)
        elif await db.plots.find_one({**search, "owner": {"$type": "string"}}, {"_id": 1}, session=session):
            raise _conflict("plot_already_owned")
        else:
            search.update(owner=None, business_id=None)
        prior = await db.plots.find_one(search, {"_id": 0}, session=session)
        if owned and not prior:
            raise _conflict("plot_already_owned")
        pid = prior["id"] if prior else str(uuid4())
        summary = {
            "id": bid, "type": business_type, "name": cfg["name"], "icon": cfg["icon"], "tier": 1,
            "level": 0, "is_zero_business": True, "expires_at": expires, "built_at": stamp,
            "last_collection": stamp, "monthly_income_ton": 0, "monthly_income_city": 0,
        }
        business = {
            **location, **summary, "business_type": business_type, "owner": user_id,
            "owner_username": user.get("username"), "plot_id": pid, "zone": plot.get("zone", "residential"),
            "skin_group": "standard", "durability": 100, "is_active": False, "pending_income": 0,
            "total_income": 0, "base_cost_ton": price, "zero_map_price": price, "zero_owned_plot": owned,
            "storage": {"capacity": bc.get_storage_capacity(business_type, 1), "items": {}},
            "workers": [], "on_sale": False, "work_status_reason": "shift_ended",
        }
        slot = plot.get("slot_id", plot.get("city_slot_id"))
        if slot is not None:
            business.update(city_island_id="city_v1", city_slot_id=slot, district_id=plot.get("district"),
                            footprint={"w": plot.get("w", 1), "h": plot.get("h", 1)})
        receipt = {"business_id": bid, "plot_id": pid, "grant_id": grant_id, "status": "active", "created_at": stamp}
        taken = await db.users.update_one({
            "id": user_id, "has_graduated_zero": {"$ne": True}, "zero_trial_claim": None,
            "tutorial_active": {"$ne": True}, "tutorial_status": {"$ne": "in_progress"},
        }, {"$set": {"zero_trial_claim": receipt}, "$addToSet": {"businesses_owned": bid, "plots_owned": pid}},
            session=session)
        if not taken.modified_count:
            raise _conflict()
        change = {"business": summary, "business_id": bid, "is_empty": False}
        if not owned:
            change.update(owner=user_id, owner_username=user.get("username"), owner_avatar=user.get("avatar"),
                          zone=business["zone"], purchased_at=stamp, price_ton=price, price_city=price * 1000)
        if prior:
            result = await db.plots.update_one({**search, "id": pid}, {"$set": change}, session=session)
            if not result.modified_count:
                raise _conflict("plot_already_owned")
        else:
            await db.plots.insert_one({**location, **change, "id": pid, "warehouses": []}, session=session)
        await db.businesses.insert_one(dict(business), session=session)
        inputs = await zb.grant_zero_consumption(db, user_id, business_type, bid, session=session)
        if not inputs:
            raise _conflict("zero_trial_grant_failed")
        lid = await register_listing(business, user, session)
        await db.transactions.insert_one({
            "_id": grant_id, "id": grant_id, "type": "zero_trial", "user_id": user_id, "plot_id": pid,
            "business_id": bid, "business_type": business_type, "amount_ton": 0, "amount_city": 0,
            "is_zero_business": True, "status": "completed", "created_at": stamp,
        }, session=session)
        summary["zero_listing_id"] = lid
        balance = float(user.get("balance_ton") or 0) + float(user.get("bonus_balance") or 0)
        return {
            "status": "built" if owned else "purchased", "business": summary, "is_zero_business": True,
            "plot": {**(prior or {}), **location, **change, "id": pid, "listing_id": lid}, "level": 0,
            "is_empty": False, "new_balance_ton": balance, "new_balance_city": balance * 1000,
        }

    try:
        return await wallet.transact(db, reserve)
    except DuplicateKeyError as exc:
        raise _conflict() from exc


def practice_inputs(business, user_id, now=None):
    """Check all owner and business bindings before exposing private inputs."""
    batch = business.get("zero_trial") or {}
    expiry = to_aware(business.get("expires_at"))
    if (not user_id or business.get("level") != 0 or not business.get("is_zero_business")
            or business.get("owner") != user_id or batch.get("user_id") != user_id
            or batch.get("business_id") != business.get("id") or not business.get("id")
            or batch.get("business_type") != business.get("business_type")
            or batch.get("grant_id") != wallet.key("zero-trial", user_id)
            or not zb.is_trial_type(business.get("business_type"))
            or not expiry or expiry <= (now or datetime.now(timezone.utc))):
        return {}
    return {key: value for key, value in (batch.get("remaining_inputs") or {}).items()
            if key in bc.RESOURCE_TYPES and 0 < value <= (batch.get("initial_inputs") or {}).get(key, 0)}


def plan_practice(business, user_id, fields, cfg, now):
    """No personal inventory, actual production, buffs, revenues, costs or contracts."""
    from core import production as p, warehouse
    if not shift_is_active(business, now):
        return "shift_ended"
    if (business.get("durability", 100) or 0) <= 0:
        return "durability_zero"
    inputs = practice_inputs(business, user_id, now)
    if not inputs:
        return "zero_trial_empty"
    recipe = p.recipe_for({"business_type": business["business_type"], "level": 1}, cfg)
    if not recipe or recipe.get("tier") != 1 or set(recipe["inputs"]) != set(inputs):
        return "zero_trial_empty"
    batch = dict(business["zero_trial"])
    elapsed = p.micros_elapsed(business, now)
    if not elapsed:
        return None
    cycle = p.plan_cycle(batch, inputs, recipe, elapsed, p.ONE, p.ONE, warehouse.business_capacity(business))
    if cycle.produced:
        for resource, units in cycle.consumed.items():
            p.move(inputs, resource, -units)
        practice = dict(batch.get("practice_output") or {})
        p.move(practice, recipe["produces"], cycle.produced)
        batch.update(remaining_inputs=inputs, practice_output=practice,
                     production_carry=cycle.carry, consumption_carry=cycle.input_carry)
        fields.update(zero_trial=batch, last_collection=now.isoformat())
    return cycle.reason
