"""One bounded set of owners, read and committed under one MongoDB snapshot."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
import uuid

from pymongo import UpdateOne

import business_config as bc
import smart_notify
from boosters import auto_shift_active
from core import production as p, warehouse, wallet
from core.business_rules import SHIFT_DURATION_HOURS, shift_is_active
from core.dtutils import to_aware
from core.notif_i18n import fmt_hours_left, render, resource_label, user_lang

BATCH = 32
IDENTITY_FIELDS = ("id", "wallet_address", "email")
USER_FIELDS = {k: 1 for k in (
    *IDENTITY_FIELDS, "resources", "inventory_version", "last_production_period", "active_resource_buffs",
    "available_skins", "skin_perks", "skin_on", "alliance_effects", "smart_state", "smart_daily",
    "language", "auto_shift_until", "decay_protected_until", "xp_x2_until", "timezone", "telegram_chat_id",
    "telegram_notifications", "notification_preferences", "balance_ton", "tutorial_active", "tutorial_status",
)}
BUSINESS_FIELDS = {k: 1 for k in (
    "id", "owner", "level", "business_type", "durability", "on_sale", "status", "storage.capacity",
    "is_zero_business", "is_seized", "last_wear_update", "last_tick", "last_collection", "skin_group",
    "shift_ends_at", "shift_started_at", "shift_end_notified", "shift_auto_started", "auto_wait_reason",
    "smart_notified", "zero_durability_since", "patron_id", "contract_id", "contract_buff", "district_id",
    "expires_at", "zero_trial", "low_res_alerts", "production_carry", "consumption_carry", "produced_total", "production_period",
)}
ELIGIBLE = {
    "paused_reason": {"$ne": "bankruptcy"}, "is_trial": {"$ne": True},
    "tutorial": {"$ne": True}, "is_seized": {"$ne": True},
}
CANDIDATES = {**ELIGIBLE, "owner": {"$gt": ""}, "$or": [
    {"on_sale": {"$ne": True}, "status": {"$ne": "on_sale"}},
    {"is_zero_business": True, "level": 0},
]}


class SnapshotConflict(Exception):
    """The owner, contract or stock changed. Discard the whole plan."""


def aliases(doc):
    return {doc.get(f) for f in IDENTITY_FIELDS if doc.get(f)}


def can_run(business):
    if business.get("on_sale") or business.get("status") == "on_sale":
        return business.get("is_zero_business") and business.get("level") == 0
    return True


def identity_query(keys):
    return {"$or": [{field: {"$in": list(keys)}} for field in IDENTITY_FIELDS]}


def identity_map(users):
    index = {}
    for u in users:
        for key in aliases(u):
            if key in index and index[key]["_id"] != u["_id"]:
                # An ambiguous legacy owner must not receive someone else's stock.
                raise ValueError("ambiguous_owner_identity")
            index[key] = u
    return index


async def owner_batches(db):
    """Stream distinct owner identifiers in index order, including idle shifts.

    Idle shifts must be revisited for auto-restart. No array of all owners is
    built, and a wallet/email alias in a later batch is deduped in MongoDB.
    """
    query = db.businesses.find(CANDIDATES, {"owner": 1, "_id": 0})
    last = None
    batch = []
    scanned = 0
    async for b in query.sort("owner", 1).batch_size(BATCH):
        scanned += 1
        if b["owner"] != last:
            last = b["owner"]
            batch.append(last)
        if len(batch) == BATCH:
            yield batch, scanned
            batch, scanned = [], 0
    if batch or scanned:
        yield batch, scanned


async def _load_businesses(db, users, cfg, now, session):
    keys = identity_map(users)
    businesses = defaultdict(list)
    contract_ids, patron_ids = [], set()
    query = {**ELIGIBLE, "owner": {"$in": list(keys)}}
    async for b in db.businesses.find(query, BUSINESS_FIELDS, session=session).sort("id", 1).batch_size(BATCH):
        if not b.get("id"):
            raise ValueError("business_id_required")
        businesses[keys[b["owner"]]["id"]].append(b)
        contract_ids.append(b["id"])
        if b.get("patron_id"):
            patron_ids.add(b["patron_id"])

    active = {}
    if contract_ids:
        fields = {k: 1 for k in ("id", "vassal_business_id", "type", "status", "expires_at", "patron_id",
                                 "material_share", "material_carry")}
        async for c in db.contracts.find(
                {"vassal_business_id": {"$in": contract_ids}, "status": "active"}, fields, session=session):
            if c.get("expires_at") and (to_aware(c["expires_at"]) or now) <= now:
                continue
            bid = c["vassal_business_id"]
            if bid in active:
                raise ValueError("multiple_active_business_contracts")
            active[bid] = c
    patrons = {}
    if patron_ids:
        fields = {"id": 1, "on_sale": 1, "status": 1, "patron_buff": 1}
        async for x in db.businesses.find({"id": {"$in": list(patron_ids)}}, fields, session=session):
            patrons[x["id"]] = x
    buffs = {}
    for group in businesses.values():
        for b in group:
            buffs[b["id"]] = p.patron_buff(b, active.get(b["id"]), patrons.get(b.get("patron_id")), cfg, now)
    caps = {u["id"]: warehouse.total_capacity(businesses[u["id"]], buffs, u) for u in users}
    return businesses, active, buffs, caps


async def listed_weights(db, users, session):
    index = identity_map(users)
    listed = Counter()
    filters = [{"seller_id": {"$in": list(index)}}]
    emails = [u["email"] for u in users if u.get("email")]
    if emails:
        filters.append({"seller_email": {"$in": emails}})
    fields = {"_id": 0, "seller_id": 1, "seller_email": 1, "resource_type": 1, "amount": 1}
    query = {"status": "active", "is_bot": {"$ne": True}, "$or": filters}
    async for item in db.market_listings.find(query, fields, session=session):
        u = index.get(item.get("seller_id")) or index.get(item.get("seller_email"))
        if u:
            listed[u["id"]] += warehouse.used_by_listing(item)
    return listed


async def _coverage(db, users, session):
    """The delivery rule scoped to this batch, without a second city scan: each owner's active contracts
    (ТЗ L5 — allocated to his businesses by deliveries.allocate_feed, one contract's amount only once)."""
    covered = defaultdict(list)
    ids = [u["id"] for u in users]
    fields = {"id": 1, "buyer_id": 1, "resource_type": 1, "daily_amount": 1, "business_ids": 1}
    query = {"status": "ACTIVE", "buyer_id": {"$in": ids}}
    async for row in db.tender_contracts.find(query, fields, session=session).sort("id", 1):
        covered[row["buyer_id"]].append(row)
    return covered


def _name(b, user):
    name = bc.BUSINESSES.get(b.get("business_type"), {}).get("name") or {}
    return name.get(user_lang(user)) or name.get("en") or b.get("business_type") or "?"


def prepare_shifts(user, group, covered, used, capacity, cfg, now, events):
    active = sum(1 for b in group if shift_is_active(b, now))
    state, kind = smart_notify.warehouse_event(user, used, capacity, active)
    if kind:
        events.append((user, kind, {"count": active, "pct": min(100, round(100 * used / capacity))}, "warehouse"))
    auto = auto_shift_active(user, now)
    ended, changes = [], defaultdict(dict)
    import deliveries
    fed = deliveries.allocate_feed(
        list(covered or []), [b for b in group if not (b.get("level") == 0 or b.get("is_zero_business"))],
        lambda b: (p.recipe_for(b, cfg) or {}).get("inputs") or {})
    for b in group:
        bid = b["id"]
        fields = changes[bid]
        if b.get("level") == 0 or b.get("is_zero_business"):
            # City Pass can still restart a shift. Only plan_practice can spend a trial batch.
            if auto and not shift_is_active(b, now) and (b.get("durability", 100) or 0) > 0:
                fields.update(shift_started_at=now.isoformat(),
                              shift_ends_at=(now + timedelta(hours=SHIFT_DURATION_HOURS)).isoformat(),
                              shift_auto_started=True)
                b.update(fields)
            continue
        recipe = p.recipe_for(b, cfg)
        need = recipe["inputs"] if recipe else {}
        supplied = bool(need) and bid in fed
        if auto or supplied:
            reason = None
            if (b.get("durability", 100) or 0) <= 0:
                reason = "durability_zero"
            elif used >= capacity:
                reason = "storage_full"
            elif any(float((user.get("resources") or {}).get(k) or 0) < qty / 24 for k, qty in need.items()):
                reason = "no_resources"
            if reason:
                if shift_is_active(b, now) and b.get("shift_auto_started"):
                    fields["shift_ends_at"] = now.isoformat()
            elif not shift_is_active(b, now):
                fields.update(shift_started_at=now.isoformat(),
                              shift_ends_at=(now + timedelta(hours=SHIFT_DURATION_HOURS)).isoformat(),
                              shift_auto_started=True)
            if reason != b.get("auto_wait_reason"):
                fields["auto_wait_reason"] = reason
            b.update(fields)
        if auto or not b.get("shift_ends_at") or b.get("shift_end_notified") == b.get("shift_ends_at"):
            continue
        end = to_aware(b["shift_ends_at"])
        if end and end <= now:
            fields["shift_end_notified"] = b["shift_ends_at"]
            if now - end <= timedelta(hours=2):
                ended.append(b)
    if ended:
        names = ", ".join(_name(b, user) for b in ended[:5]) + ("…" if len(ended) > 5 else "")
        events.append((user, "shift_ended", {
            "names": names, "count": len(ended), "business_ids": ",".join(b["id"] for b in ended)
        }, "shift:" + max(str(b["shift_ends_at"]) for b in ended)))
    return state, changes


def _low_alerts(user, b, recipe, fields, notifications, now):
    alerts = dict(b.get("low_res_alerts") or {})
    lang = user_lang(user)
    for key, daily in recipe["inputs"].items():
        if daily <= 0:
            continue
        current = (user.get("resources") or {}).get(key, 0)
        left = float(current) / daily * 24
        if left > 12:
            alerts.pop(key, None)
            continue
        stopped = fields["work_status_reason"] == "no_resources" and current < daily / 1440
        level = 3 if stopped else 2 if left <= .5 else 1 if left <= 3 else 0
        if level <= alerts.get(key, -1):
            continue
        alerts[key] = level
        template = "low_res_stopped" if stopped else "low_res_hours_1" if level == 2 else "low_res_hours_n"
        values = {"biz": _name(b, user), "res": resource_label(key, lang, icon=False),
                  "h": 3 if level == 1 else 12, "hl": fmt_hours_left(left, lang)}
        title, msg = render(template, lang, **values)
        notifications.append({
            "id": str(uuid.uuid4()), "user_id": user["id"], "type": "low_resource",
            "priority": "error" if stopped else "warning", "title": title, "message": msg,
            "payload": {"i18n_key": template, "i18n_vars": values}, "resource": key,
            "business_id": b["id"], "threshold_idx": level, "read": False, "created_at": now.isoformat(),
        })
    if alerts != (b.get("low_res_alerts") or {}):
        fields["low_res_alerts"] = alerts


def _wear_alert(user, b, recipe, fields, output_mult, events):
    wear = fields["durability"]
    kind, flags = smart_notify.durability_event(b, b.get("durability", 100), wear)
    if flags != (b.get("smart_notified") or {}):
        fields["smart_notified"] = flags
    if kind:
        values = {"name": _name(b, user), "pct": int(wear)}
        if kind == "durability_penalty":
            full = p.decimal(recipe["output"]) * output_mult / 24
            values.update(threshold=smart_notify.DURABILITY_PENALTY, now=f"{full * Decimal('0.8'):.2f}",
                          full=f"{full:.2f}", icon=bc.RESOURCE_TYPES[recipe["produces"]].get("icon", ""))
        events.append((user, kind, values, b["id"]))


def _work(fields, reason):
    stopped = reason == "durability_zero"
    fields.update(is_active=not reason, work_status="stopped" if stopped else "idle" if reason else "active",
                  work_status_reason=reason)


def _cost_stats(stats, b, recipe, cycle, elapsed, cfg):
    tier, level, resource = recipe["tier"], b.get("level", 1), recipe["produces"]
    maintenance = bc.MAINTENANCE_COSTS.get(tier, {}).get(level, .05) * elapsed / p.DAY_US
    price = .01 if resource == "profit_ton" else max(.01, cfg["prices"].get(resource, .01))
    gross = cycle.produced / p.MICRO * price
    tax = gross * bc.TIER_TAXES.get(tier, .15)
    stats["tax"] += tax + ((gross - tax) * .01 if b.get("patron_id") else 0)
    stats["maintenance"] += maintenance


def plan_business(b, user, fields, contract_buff, capacity, listed, run, cfg, stats, events, notifications):
    now = to_aware(run["as_of"])
    period = run["_id"]
    fields.update(last_tick=now.isoformat(), last_wear_update=now.isoformat(),
                  production_period=period, economy_config_version=cfg["version"])
    if b.get("level") == 0 or b.get("is_zero_business"):
        from core.zero_trial import plan_practice
        _work(fields, plan_practice(b, user["id"], fields, cfg, now))
        return None
    recipe = p.recipe_for(b, cfg)
    if not shift_is_active(b, now) or not recipe:
        _work(fields, (b.get("auto_wait_reason") or "shift_ended") if recipe else "unknown_recipe")
        return None

    effects = p.effective_buffs(user, b, contract_buff, cfg, now)
    capped = p.modifiers(effects, run["seed"], b["id"], capped=True)
    legacy = p.modifiers(effects, run["seed"], b["id"], capped=False)
    if capped != legacy:
        stats["cap_differences"] += 1
    out, cost, chance = capped if cfg["enforce_caps"] else legacy
    # Realised multipliers of this minute (after the critical / free-cycle
    # rolls) plus the stack, the caps and which of them cut it (M11).
    applied = {"output": float(out), "inputs": float(cost), "critical_chance": float(chance)}
    fields["production_effects"] = {
        **applied, **p.summary(effects, cfg["enforce_caps"]), "period_id": period,
    }
    durability = p.calculate_effective_wear(b, effects, cfg, now)
    elapsed = p.micros_elapsed(b, now)
    if durability > 0 and not elapsed:
        # A newly auto-started shift has no accrued time yet.
        _work(fields, None)
        return None
    stock = user.setdefault("resources", {})
    penalty = Decimal("0.8") if durability < 50 else p.ONE
    cycle = p.plan_cycle(b, stock, recipe, elapsed, out * penalty if durability else p.ZERO, cost, capacity, listed)
    if cycle.reason == "no_resources":
        durability = p.calculate_effective_wear(b, effects, cfg, now, shortage=True)
    fields["durability"] = durability
    _wear_alert(user, b, recipe, fields, min(effects.output, p.MAX_OUTPUT) if cfg["enforce_caps"] else effects.output, events)
    if durability <= 0:
        fields.update(status="stopped", zero_durability_since=b.get("zero_durability_since") or now.isoformat())
        _work(fields, "durability_zero")
        return None

    fields.update(last_collection=now.isoformat(), production_partial=cycle.partial)
    if b.get("zero_durability_since"):
        fields["zero_durability_since"] = None
    _work(fields, cycle.reason)
    _cost_stats(stats, b, recipe, cycle, elapsed, cfg)
    key = recipe["produces"]
    if cycle.produced:
        p.apply_cycle(stock, key, cycle)
        fields.update(production_carry=cycle.carry, consumption_carry=cycle.input_carry)
        produced_total = dict(b.get("produced_total") or {})
        p.move(produced_total, key, cycle.produced)
        fields[f"produced_total.{key}"] = produced_total[key]
        stats["outputs." + key] += cycle.produced
        # Compare rounding alone on the same realised interval. This is
        # diagnostic, never a reconstructed historical compensation.
        old = int(round(cycle.produced / p.MICRO, 2) * p.MICRO + .5)
        stats["rounding_delta_micro." + key] += cycle.produced - old
        for resource, qty in cycle.consumed.items():
            stats["inputs." + resource] += qty
        if cycle.partial:
            stats["partial"] += 1
    _low_alerts(user, b, recipe, fields, notifications, now)
    if not cycle.produced:
        return None
    return {
        "_id": wallet.key("production", period, b["id"]), "type": "production",
        "period_id": period, "user_id": user["id"], "business_id": b["id"],
        "economy_config_version": cfg["version"], "inputs_micro": cycle.consumed,
        "outputs_micro": {key: cycle.produced}, "production_carry": cycle.carry,
        "created_at": now.isoformat(), "partial": cycle.partial,
        "effects": {**applied, "limited": fields["production_effects"]["limited"],
                    "caps_applied": cfg["enforce_caps"]},
    }


def _material_transfer(contract, movement, owner, patron, caps, listed, operations):
    if not patron or owner["id"] == patron["id"]:
        raise ValueError("invalid_material_patron")
    share = p.decimal(contract.get("material_share", .15))
    if share > 1:
        raise ValueError("invalid_material_share")
    key, quantity = next(iter(movement["outputs_micro"].items()))
    previous = contract.get("material_carry") or 0
    if not isinstance(previous, int) or not 0 <= previous < p.MICRO:
        raise ValueError("invalid_material_carry")
    units, carry = divmod(quantity * int(share * p.MICRO) + previous, p.MICRO)
    # Sub-micro transfers keep a carry. A full patron's share stays with
    # the producer and never causes a violation or an artificial debt.
    stock = patron.setdefault("resources", {})
    uid = patron["id"]
    slots = max(0, caps[uid] - warehouse.used_by_resources(stock) - listed[uid])
    weight = bc.get_warehouse_weight(key)
    units = min(units, slots * p.MICRO // weight)
    if units and (p.available(stock, key) % p.MICRO + units) // p.MICRO * weight > slots:
        units = max(0, (slots // weight + 1) * p.MICRO - 1 - p.available(stock, key) % p.MICRO)
    update = {"$set": {"material_carry": carry}}
    if units:
        p.move(owner["resources"], key, -units)
        p.move(stock, key, units)
        movement.update(patron_id=uid, patron_micro={key: units}, contract_id=contract["id"])
        update["$inc"] = {"total_patron_income": float(p.amount(units))}
    operations.append(UpdateOne({"_id": contract["_id"], "status": "active"}, update))


def inventory_update(user, before, extra=None):
    """CAS protects the read set even against legacy non-versioned writers."""
    match = {"_id": user["_id"], "inventory_version": user.get("inventory_version")}
    fields = dict(extra or {})
    for key, value in (user.get("resources") or {}).items():
        if before.get(key) != value:
            if key not in bc.RESOURCE_TYPES:
                raise ValueError("invalid_inventory_key")
            match["resources." + key] = before.get(key)
            fields["resources." + key] = value
    if not fields:
        return None
    fields["inventory_schema_version"] = p.SCHEMA
    return UpdateOne(match, {"$set": fields, "$inc": {"inventory_version": 1}})


async def write_batch(collection, operations, session):
    if operations:
        result = await collection.bulk_write(operations, ordered=True, session=session)
        if result.matched_count != len(operations):
            raise SnapshotConflict("batch_cas_failed")


async def process_batch(db, keys, run, cfg, session, *, preview=False):
    """All mutable state is callback-local. Transaction retries re-read it."""
    now = to_aware(run["as_of"])
    period = run["_id"]
    stats = Counter()
    events, notifications, movements = [], [], []
    business_ops, contract_ops, user_ops = [], [], []
    users = [u async for u in db.users.find(identity_query(keys), USER_FIELDS, session=session)]
    owner_index = identity_map(users)
    stats["users_read"] = len(users)
    stats["missing_owners"] = sum(key not in owner_index for key in keys)
    owners = [u for u in users if u.get("id") and (u.get("last_production_period") or -1) < period
              and not u.get("tutorial_active") and u.get("tutorial_status") != "in_progress"]
    stats["owners_skipped"] = len(users) - len(owners)
    if not owners:
        return stats, events
    groups, contracts, buffs, caps = await _load_businesses(db, owners, cfg, now, session)
    all_users = list(owners)
    recipient_keys = {c.get("patron_id") for c in contracts.values()
                      if c.get("type") == "raw_material" and c.get("patron_id")}
    missing = recipient_keys - set(identity_map(owners))
    if missing:
        recipients = [u async for u in db.users.find(identity_query(missing), USER_FIELDS, session=session)]
        stats["users_read"] += len(recipients)
        all_users.extend(recipients)
        _, _, _, extra_cap = await _load_businesses(db, recipients, cfg, now, session)
        caps.update(extra_cap)
    people = identity_map(all_users)
    listed = await listed_weights(db, all_users, session)
    coverage = await _coverage(db, owners, session) if cfg["auto_delivery"] else {}
    previous_stock = {u["id"]: dict(u.get("resources") or {}) for u in all_users}
    user_fields = {}
    for u in sorted(owners, key=lambda x: x["id"]):
        uid = u["id"]
        group = [b for b in groups[uid] if can_run(b) and (b.get("production_period") or -1) < period]
        if not group:
            stats["owners_skipped"] += 1
            continue
        stats["owners_processed"] += 1
        used = warehouse.used_by_resources(u.get("resources")) + listed[uid]
        state, changes = prepare_shifts(u, group, coverage.get(uid, []), used, caps[uid], cfg, now, events)
        extra = {"last_production_period": period, "economy_config_version": cfg["version"]}
        if state != (u.get("smart_state") or {}).get("warehouse", "ok"):
            extra["smart_state.warehouse"] = state
        user_fields[uid] = extra
        bankrupt = (u.get("balance_ton") or 0) < -10
        if bankrupt:
            stats["bankruptcies"] += 1
        for b in group:
            bid = b["id"]
            stats["businesses_processed"] += 1
            if "production_carry" not in b:
                stats["legacy_businesses"] += 1
            fields = changes[bid]
            movement = plan_business(b, u, fields, buffs[bid], caps[uid], listed[uid],
                                     run, cfg, stats, events, notifications)
            if movement:
                contract = contracts.get(bid)
                if contract and contract.get("type") == "raw_material":
                    patron = people.get(contract.get("patron_id"))
                    _material_transfer(contract, movement, u, patron, caps, listed, contract_ops)
                movements.append(movement)
            else:
                stats["skips." + (fields.get("work_status_reason") or "just_started")] += 1
            if bankrupt:
                fields.update(is_active=False, paused_reason="bankruptcy")
            guard = {"_id": b["_id"], "owner": b["owner"], "durability": b.get("durability"),
                     "last_wear_update": b.get("last_wear_update"), "production_period": b.get("production_period")}
            business_ops.append(UpdateOne(guard, {"$set": fields}))
    for user in all_users:
        uid = user["id"]
        update = inventory_update(user, previous_stock[uid], user_fields.get(uid))
        if update is not None:
            user_ops.append(update)
    if not preview:
        await write_batch(db.businesses, business_ops, session)
        await write_batch(db.users, user_ops, session)
        await write_batch(db.contracts, contract_ops, session)
        if movements:
            await db.resource_transactions.insert_many(movements, ordered=True, session=session)
        if notifications:
            await db.notifications.insert_many(notifications, ordered=True, session=session)
    return stats, events
