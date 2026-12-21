"""GRAM City — boosters («Усилители»): non-tradable items and their effects.

Rewards of the City Pass (and future systems) are ITEMS, in the style of the
tutorial tier-3 reward: they cannot be sold or transferred, take no warehouse
space and are activated by the player on the Resources page → «Усилители».

Item keys (users.boosters.<key> = count)
    auto_shift_<H>h       — shifts of all the player's businesses restart by
                            themselves for H hours (users.auto_shift_until)
    warehouse_guard_<H>h  — no midnight warehouse decay for H hours
                            (users.decay_protected_until, same as comeback)
    xp_x2_<H>h            — all City Pass XP doubled for H hours (users.xp_x2_until)
    repair_all            — every business of the player back to 100 %
Granted directly (no item):
    streak_shield         — +1 streak shield (max 2, comeback.add_shields)
    t3:<resource>         — +1 `<resource>_tutorial`: the unsellable tier-3
                            item, activated as a buff via /api/resource-buffs

A reward is a dict: {"type": "auto_shift", "hours": 24, "count": 1},
{"type": "warehouse_guard", "hours": 24}, {"type": "repair_all"},
{"type": "streak_shield"}, {"type": "t3", "resource": "neuro_core"},
{"type": "resource", "resource": "chips", "count": 20} — an ordinary (sellable) resource on the warehouse; the admin
puts it only on the City Pass PREMIUM track (city_pass.save_config), it needs room on the warehouse.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

logger = logging.getLogger(__name__)

REWARD_TYPES = ("auto_shift", "warehouse_guard", "xp_x2", "repair_all", "streak_shield", "t3", "resource")
RESOURCE_REWARD_MAX = 100_000            # units of one resource in one reward

# ── capacity: a player holds at most BOOSTER_CAP boosters (items + gifted tier-3 units; the player's OWN tier-3
#    resources from the warehouse do not count). A booster that does not fit becomes an OFFER: take $CITY on the
#    bonus balance instead (SWAP_CITY_VIP for a VIP player, SWAP_CITY_BASE otherwise), or take the booster once there
#    is room. An offer not decided in OFFER_DAYS is exchanged for the $CITY automatically — nothing is ever lost.
# VIP = a Founder Pass holder (share active / completed — the «VIP» badge) OR City Pass Premium of the current
# season. The amount is decided when the offer is DECIDED (swap / auto-swap), not when it is created: a player
# who becomes VIP while an offer waits gets the VIP amount.
BOOSTER_CAP = 10
SWAP_CITY_VIP = 100
SWAP_CITY_BASE = 50
SWAP_CITY = SWAP_CITY_VIP          # the most an offer can give (kept for old imports)
OFFER_DAYS = 7
FIELD = {"auto_shift": "auto_shift_until", "warehouse_guard": "decay_protected_until", "xp_x2": "xp_x2_until"}


def _kind(key: str) -> str:
    return "repair_all" if key == "repair_all" else key.rsplit("_", 1)[0]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def item_key(reward: Dict[str, Any]) -> Optional[str]:
    t = reward.get("type")
    if t == "auto_shift":
        return f"auto_shift_{int(reward.get('hours', 24))}h"
    if t == "warehouse_guard":
        return f"warehouse_guard_{int(reward.get('hours', 24))}h"
    if t == "xp_x2":
        return f"xp_x2_{int(reward.get('hours', 12))}h"
    if t == "repair_all":
        return "repair_all"
    return None


def validate_reward(r: Dict[str, Any]) -> Dict[str, Any]:
    from business_config import RESOURCE_TYPES
    t = r.get("type")
    if t not in REWARD_TYPES:
        raise HTTPException(status_code=400, detail=f"unknown reward type {t}")
    out: Dict[str, Any] = {"type": t, "count": max(1, int(r.get("count", 1) or 1))}
    if t == "resource":
        res = r.get("resource")
        if res not in RESOURCE_TYPES or str(res).endswith("_tutorial"):
            raise HTTPException(status_code=400, detail=f"unknown resource {res}")
        if out["count"] > RESOURCE_REWARD_MAX:
            raise HTTPException(status_code=400, detail=f"count must be 1..{RESOURCE_REWARD_MAX}")
        out["resource"] = res
    if t in ("auto_shift", "warehouse_guard", "xp_x2"):
        h = int(r.get("hours", 24) or 24)
        if h < 1 or h > 24 * 30:
            raise HTTPException(status_code=400, detail="hours must be 1..720")
        out["hours"] = h
    if t == "t3":
        res = r.get("resource")
        if (RESOURCE_TYPES.get(res) or {}).get("tier") != 3:
            raise HTTPException(status_code=400, detail=f"{res} is not a tier-3 resource")
        out["resource"] = res
    return out


# ───────────────────────────── capacity & offers ─────────────────────────────
def held_count(user_doc: Optional[Dict[str, Any]]) -> int:
    """Boosters the player holds: items (users.boosters) + gifted tier-3 units (resources.<res>_tutorial)."""
    u = user_doc or {}
    n = sum(max(0, int(v or 0)) for v in (u.get("boosters") or {}).values())
    for k, v in (u.get("resources") or {}).items():
        if k.endswith("_tutorial"):
            try:
                n += max(0, int(float(v or 0)))
            except (TypeError, ValueError):
                pass
    return n


async def _add_units(db, uid: str, field: str, want: int) -> int:
    """Add up to `want` units of `field` without passing BOOSTER_CAP. Optimistic concurrency on users.booster_rev:
    two parallel grants can't both use the last free slot. Returns how many were added."""
    for _ in range(8):
        u = await db.users.find_one({"id": uid}, {"_id": 0, "id": 1, "boosters": 1, "resources": 1, "booster_rev": 1})
        if u is None:                 # (a projection of a user with none of these fields is {} — still a user)
            return 0
        give = min(int(want), max(0, BOOSTER_CAP - held_count(u)))
        if give <= 0:
            return 0
        rev = u.get("booster_rev")
        flt = {"id": uid, "booster_rev": rev} if rev is not None else {"id": uid, "booster_rev": {"$exists": False}}
        r = await db.users.update_one(flt, {"$inc": {field: give, "booster_rev": 1}})
        if r.modified_count:
            return give
    return 0


async def is_vip(db, uid: str) -> bool:
    """VIP for the booster exchange: a Founder Pass holder or City Pass Premium of the current season."""
    try:
        import founder_pass as _fp
        if (await _fp.user_perks(db, uid)).get("investor"):
            return True
    except Exception as e:
        logger.debug(f"vip check (founder pass): {e}")
    try:
        import city_pass as _cp
        cfg = await _cp.get_config(db)
        if await db.city_pass_progress.find_one({"user_id": uid, "season_id": cfg.get("season_id"), "premium": True},
                                                {"_id": 1}):
            return True
    except Exception as e:
        logger.debug(f"vip check (city pass): {e}")
    return False


async def swap_rate(db, uid: str) -> int:
    """$CITY for one booster that did not fit: 100 with VIP, 50 without."""
    return SWAP_CITY_VIP if await is_vip(db, uid) else SWAP_CITY_BASE


def _offer_public(o: Dict[str, Any], city: Optional[int] = None) -> Dict[str, Any]:
    out = {k: o.get(k) for k in ("id", "kind", "key", "hours", "resource", "source", "created_at", "expires_at")}
    out["city"] = city if city is not None else o.get("city")
    return out


async def _make_offers(db, uid: str, n: int, *, kind: str, key: Optional[str] = None,
                       resource: Optional[str] = None, source: str = "") -> List[Dict[str, Any]]:
    import uuid
    now = _now()
    hours = None
    if kind == "item" and key and key != "repair_all":
        try:
            hours = int(key.rsplit("_", 1)[1].rstrip("h"))
        except (ValueError, IndexError):
            hours = None
    docs = [{"id": str(uuid.uuid4()), "user_id": uid, "kind": kind, "key": key, "hours": hours, "resource": resource,
             "source": source, "status": "pending", "created_at": now.isoformat(),
             "expires_at": (now + timedelta(days=OFFER_DAYS)).isoformat()} for _ in range(max(0, int(n)))]
    if not docs:
        return []
    await db.booster_offers.insert_many([dict(d) for d in docs])
    rate = await swap_rate(db, uid)
    try:
        from core.notify import notify_user
        await notify_user(db, uid, "", "", type_key="booster_offer", priority="high", i18n_key="booster_offer",
                          i18n_vars={"n": len(docs), "max": BOOSTER_CAP, "city": rate * len(docs), "days": OFFER_DAYS},
                          payload={"offers": [d["id"] for d in docs], "open_path": "/resources?tab=boosters"})
    except Exception as e:
        logger.warning(f"booster offer notify failed: {e}")
    return [_offer_public(d, rate) for d in docs]


async def store_item(db, uid: str, key: str, n: int = 1, source: str = "") -> Dict[str, Any]:
    """Put `n` items into the inventory as far as it holds; the rest become offers."""
    got = await _add_units(db, uid, f"boosters.{key}", n)
    offers = await _make_offers(db, uid, n - got, kind="item", key=key, source=source) if got < n else []
    return {"stored": got, "offers": offers}


async def store_t3(db, uid: str, resource: str, n: int = 1, source: str = "") -> Dict[str, Any]:
    got = await _add_units(db, uid, f"resources.{resource}_tutorial", n)
    offers = await _make_offers(db, uid, n - got, kind="t3", resource=resource, source=source) if got < n else []
    return {"stored": got, "offers": offers}


async def fit_starter_gift(db, uid: str, resource: str) -> Optional[Dict[str, Any]]:
    """The one-time starter tier-3 gift (tutorial / guide / «Путь новичка») is granted by its own flow together with
    its flags; right after it, if the inventory is over the cap, that unit becomes an offer instead."""
    u = await db.users.find_one({"id": uid}, {"_id": 0, "boosters": 1, "resources": 1})
    if held_count(u) <= BOOSTER_CAP:
        return None
    r = await db.users.update_one({"id": uid, f"resources.{resource}_tutorial": {"$gte": 1}},
                                  {"$inc": {f"resources.{resource}_tutorial": -1, "booster_rev": 1}})
    if not r.modified_count:
        return None
    return (await _make_offers(db, uid, 1, kind="t3", resource=resource, source="starter"))[0]


async def _credit_city(db, uid: str, city: float, offer_id: str, note: str) -> None:
    """The $CITY of a swapped booster → the BONUS balance (spendable in the game, not withdrawable)."""
    import uuid
    ton = round(float(city) / 1000.0, 6)
    await db.users.update_one({"id": uid, "bonus_balance": None}, {"$set": {"bonus_balance": 0.0}})
    await db.users.update_one({"id": uid}, {"$inc": {"bonus_balance": ton}})
    now = _now().isoformat()
    try:
        await db.transactions.insert_one({
            "id": str(uuid.uuid4()), "tx_type": "booster_swap", "type": "booster_swap", "user_id": uid,
            "amount": ton, "amount_ton": ton, "reward_city": city, "balance": "bonus", "offer_id": offer_id,
            "description": f"{note}: +{city:g} $CITY (bonus)", "status": "completed", "created_at": now, "completed_at": now})
    except Exception as e:
        logger.warning(f"booster swap tx log failed: {e}")


async def pending_offers(db, uid: str) -> List[Dict[str, Any]]:
    rows = await db.booster_offers.find({"user_id": uid, "status": "pending"}, {"_id": 0}).sort("created_at", 1).to_list(200)
    if not rows:
        return []
    rate = await swap_rate(db, uid)
    return [_offer_public(o, rate) for o in rows]


async def swap_offer(db, uid: str, offer_id: str, rate: Optional[int] = None) -> Dict[str, Any]:
    """Take the $CITY instead of the booster (100 with VIP, 50 without — at the moment of the decision).
    Atomic: an offer is decided once; the amount paid is stored on the offer."""
    if rate is None:
        rate = await swap_rate(db, uid)
    o = await db.booster_offers.find_one_and_update(
        {"id": offer_id, "user_id": uid, "status": "pending"},
        {"$set": {"status": "swapped", "decided_at": _now().isoformat(), "city": rate}})
    if not o:
        raise HTTPException(status_code=409, detail="offer_closed")
    await _credit_city(db, uid, float(rate), offer_id, "Booster exchanged")
    return {"ok": True, "city": rate}


async def swap_all(db, uid: str) -> Dict[str, Any]:
    total, n = 0.0, 0
    rate = await swap_rate(db, uid)
    for o in await pending_offers(db, uid):
        try:
            r = await swap_offer(db, uid, o["id"], rate)
            total += float(r["city"])
            n += 1
        except HTTPException:
            pass
    return {"ok": True, "swapped": n, "city": total}


async def claim_offer(db, uid: str, offer_id: str) -> Dict[str, Any]:
    """Take the booster itself — only when there is room for it."""
    o = await db.booster_offers.find_one_and_update(
        {"id": offer_id, "user_id": uid, "status": "pending"}, {"$set": {"status": "claiming"}})
    if not o:
        raise HTTPException(status_code=409, detail="offer_closed")
    field = f"boosters.{o['key']}" if o.get("kind") == "item" else f"resources.{o.get('resource')}_tutorial"
    if await _add_units(db, uid, field, 1) != 1:
        await db.booster_offers.update_one({"id": offer_id, "status": "claiming"}, {"$set": {"status": "pending"}})
        raise HTTPException(status_code=409, detail="boosters_full")
    await db.booster_offers.update_one({"id": offer_id}, {"$set": {"status": "claimed", "decided_at": _now().isoformat()}})
    return {"ok": True}


async def activate_offer(db, uid: str, offer_id: str) -> Dict[str, Any]:
    """Switch the offered booster on RIGHT NOW: it never enters the inventory, so it needs no free slot — the way
    out when the inventory is full. The usual rules of activation apply (max 2 effects at once; a tier-3 buff needs
    a business and must not be running already). Atomic: the offer is decided once; on a refusal it stays pending."""
    o = await db.booster_offers.find_one({"id": offer_id, "user_id": uid, "status": "pending"}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=409, detail="offer_closed")
    if o.get("kind") == "item":                       # check first: a refused offer must stay as it was
        await _check_item(db, uid, o.get("key") or "")
    o = await db.booster_offers.find_one_and_update({"id": offer_id, "user_id": uid, "status": "pending"},
                                                    {"$set": {"status": "activating"}})
    if not o:
        raise HTTPException(status_code=409, detail="offer_closed")
    try:
        if o.get("kind") == "item":
            out = await _apply_item(db, uid, o["key"])
        else:
            from routes.buffs import activate_t3
            user = await db.users.find_one({"id": uid}, {"_id": 0}) or {}
            out = await activate_t3(db, user, f"{o.get('resource')}_tutorial", consume=False)
    except Exception:
        await db.booster_offers.update_one({"id": offer_id, "status": "activating"}, {"$set": {"status": "pending"}})
        raise
    await db.booster_offers.update_one({"id": offer_id}, {"$set": {"status": "activated", "decided_at": _now().isoformat()}})
    return {"ok": True, "kind": o.get("kind"), "key": o.get("key"), "resource": o.get("resource"), "result": out}


async def expire_offers(db, uid: Optional[str] = None) -> int:
    """Offers older than OFFER_DAYS are exchanged for $CITY automatically (and the player is told)."""
    flt: Dict[str, Any] = {"status": "pending", "expires_at": {"$lt": _now().isoformat()}}
    if uid:
        flt["user_id"] = uid
    per_user: Dict[str, float] = {}
    rates: Dict[str, int] = {}
    for o in await db.booster_offers.find(flt, {"_id": 0}).to_list(2000):
        ou = o["user_id"]
        if ou not in rates:
            rates[ou] = await swap_rate(db, ou)
        got = await db.booster_offers.find_one_and_update(
            {"id": o["id"], "status": "pending"},
            {"$set": {"status": "auto_swapped", "decided_at": _now().isoformat(), "city": rates[ou]}})
        if not got:
            continue
        city = float(rates[ou])
        await _credit_city(db, got["user_id"], city, got["id"], "Booster exchanged automatically")
        per_user[got["user_id"]] = per_user.get(got["user_id"], 0.0) + city
    for u, city in per_user.items():
        try:
            from core.notify import notify_user
            await notify_user(db, u, "", "", type_key="booster_offer", i18n_key="booster_offer_expired",
                              i18n_vars={"city": int(city) if city == int(city) else city})
        except Exception as e:
            logger.warning(f"booster offer expiry notify failed: {e}")
    return len(per_user)


async def ensure_indexes(db) -> None:
    await db.booster_offers.create_index([("user_id", 1), ("status", 1)])
    await db.booster_offers.create_index([("status", 1), ("expires_at", 1)])
    await db.booster_offers.create_index("id", unique=True)


async def grant(db, uid: str, reward: Dict[str, Any], source: str = "") -> Dict[str, Any]:
    """Give a reward to the player. Returns what was granted (and the offers for what did not fit)."""
    r = validate_reward(reward)
    n = r["count"]
    if r["type"] == "streak_shield":
        import comeback
        got = await comeback.add_shields(uid, n, db=db)
        return {**r, "shields_now": got}
    if r["type"] == "t3":
        return {**r, **(await store_t3(db, uid, r["resource"], n, source))}
    if r["type"] == "resource":
        # an ordinary resource: straight to the warehouse (the caller checked the room — resource_rewards_fit)
        await db.users.update_one({"id": uid}, {"$inc": {f"resources.{r['resource']}": n}})
        return {**r, "added": n}
    key = item_key(r)
    return {**r, "item": key, **(await store_item(db, uid, key, n, source))}


async def resource_rewards_fit(db, uid: str, rewards: List[Dict[str, Any]]) -> None:
    """409 when the ordinary-resource rewards of one claim do not fit on the player's warehouse (nothing is given)."""
    need: Dict[str, float] = {}
    for r in rewards or []:
        if (r or {}).get("type") == "resource":
            need[r["resource"]] = need.get(r["resource"], 0) + int(r.get("count", 1) or 1)
    if not need:
        return
    from core import warehouse
    user = await db.users.find_one({"id": uid}, {"_id": 0})
    fit = await warehouse.fits(db, user or {}, need)
    if not fit.get("ok"):
        raise HTTPException(status_code=409, detail=f"Недостаточно места на складе: нужно {int(fit.get('need', 0))}, "
                                                    f"свободно {int(fit.get('free', 0))}. Освободите склад и заберите награду.")


async def _check_item(db, uid: str, key: str) -> None:
    """An item key the player may switch on now: known, and not over the limit of 2 effects (core/effects.py)."""
    if _kind(key) not in FIELD and key != "repair_all":
        raise HTTPException(status_code=400, detail="Unknown item")
    if key != "repair_all":
        from core.effects import can_activate, LIMIT_DETAIL
        u0 = await db.users.find_one({"id": uid}, {"_id": 0}) or {}
        if not can_activate(u0, _kind(key)):
            raise HTTPException(status_code=409, detail=LIMIT_DETAIL)


async def activate(db, uid: str, key: str) -> Dict[str, Any]:
    """Use one item. Atomic: an item is never spent twice."""
    await _check_item(db, uid, key)
    res = await db.users.update_one({"id": uid, f"boosters.{key}": {"$gte": 1}}, {"$inc": {f"boosters.{key}": -1}})
    if res.modified_count == 0:
        raise HTTPException(status_code=400, detail="Нет такого усилителя")
    return await _apply_item(db, uid, key)


async def _apply_item(db, uid: str, key: str) -> Dict[str, Any]:
    """The effect of one item (the caller has already taken the item, or the offer that stood for it)."""
    u = await db.users.find_one({"id": uid}, {"_id": 0}) or {}
    now = _now()
    if key == "repair_all":
        from core.helpers import resolve_owner_keys, owner_businesses_query
        keys = await resolve_owner_keys(db, uid)
        r = await db.businesses.update_many({**owner_businesses_query(keys), "is_trial": {"$ne": True}},
                                            {"$set": {"durability": 100, "zero_durability_since": None,
                                                      "last_wear_update": now.isoformat()}})
        return {"ok": True, "repaired": r.modified_count}
    hours = int(key.rsplit("_", 1)[1].rstrip("h"))
    field = FIELD[_kind(key)]
    base = max(now, _parse(u.get(field)) or now)          # stacks with what is already running
    until = (base + timedelta(hours=hours)).isoformat()
    await db.users.update_one({"id": uid}, {"$set": {field: until}})
    return {"ok": True, field: until}


async def inventory(db, uid: str) -> Dict[str, Any]:
    from business_config import RESOURCE_TYPES
    try:
        await expire_offers(db, uid)
    except Exception as e:
        logger.warning(f"booster offers expiry failed: {e}")
    u = await db.users.find_one({"id": uid}, {"_id": 0}) or {}
    now = _now()
    items: List[Dict[str, Any]] = []
    for key, cnt in (u.get("boosters") or {}).items():
        if int(cnt or 0) > 0:
            kind = "repair_all" if key == "repair_all" else key.rsplit("_", 1)[0]
            items.append({"key": key, "kind": kind, "count": int(cnt),
                          "hours": int(key.rsplit("_", 1)[1].rstrip("h")) if key != "repair_all" else None})
    # tier-3 boosters: ONLY the gift units (`<res>_tutorial` — tutorial, quests, City Pass): they can't be sold.
    # The player's own tier-3 stock (produced / bought) is a sellable resource: it stays on the warehouse and is
    # switched on from its card there. Activating `<res>_tutorial` spends a gift unit only (routes/buffs.py).
    from routes.buffs import RESOURCE_BUFFS
    res = u.get("resources") or {}
    t3_items = []
    for base, buff in RESOURCE_BUFFS.items():
        gift = int(float(res.get(f"{base}_tutorial", 0) or 0))
        if gift <= 0:
            continue
        meta = RESOURCE_TYPES.get(base) or {}
        t3_items.append({"key": f"{base}_tutorial", "resource": base, "count": gift, "gift": gift,
                         "name_ru": meta.get("name_ru"), "name_en": meta.get("name_en"), "icon": meta.get("icon"),
                         "effect_type": buff["effect_type"], "effect_value": buff["effect_value"],
                         "duration_days": buff["duration_days"]})
    active = []
    for kind, field in FIELD.items():
        t = _parse(u.get(field))
        if t and t > now:
            active.append({"kind": kind, "until": t.isoformat()})
    for b in u.get("active_resource_buffs") or []:
        t = _parse(b.get("expires_at"))
        if t and t > now:
            active.append({"kind": "t3_buff", "resource": b.get("resource_id"), "until": t.isoformat(),
                           "name": b.get("buff_name") or b.get("name"), "icon": b.get("buff_icon") or b.get("icon"),
                           "effect_type": b.get("effect_type"), "effect_value": b.get("effect_value")})
    vip = await is_vip(db, uid)
    return {"items": sorted(items, key=lambda x: x["key"]), "t3_items": t3_items, "active": active,
            "streak_shields": int(u.get("streak_shields") or 0),
            "capacity": {"used": held_count(u), "max": BOOSTER_CAP},
            "offers": await pending_offers(db, uid), "swap_city": SWAP_CITY_VIP if vip else SWAP_CITY_BASE,
            "swap_city_vip": SWAP_CITY_VIP, "swap_city_base": SWAP_CITY_BASE, "vip": vip,
            "offer_days": OFFER_DAYS}


def auto_shift_active(user_doc: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    t = _parse((user_doc or {}).get("auto_shift_until"))
    return bool(t and t > (now or _now()))


def create_boosters_router(db, get_current_user) -> APIRouter:
    r = APIRouter(prefix="/api/boosters", tags=["boosters"])

    @r.get("")
    async def get_inventory(current_user=Depends(get_current_user)):
        return await inventory(db, current_user.id)

    @r.post("/activate/{key}")
    async def post_activate(key: str, current_user=Depends(get_current_user)):
        return await activate(db, current_user.id, key)

    # a booster that did not fit (inventory full): take $CITY instead (100 with VIP, 50 without), or the booster once there is room
    @r.post("/offers/{offer_id}/swap")
    async def post_swap(offer_id: str, current_user=Depends(get_current_user)):
        return await swap_offer(db, current_user.id, offer_id)

    @r.post("/offers/swap-all")
    async def post_swap_all(current_user=Depends(get_current_user)):
        return await swap_all(db, current_user.id)

    @r.post("/offers/{offer_id}/claim")
    async def post_claim(offer_id: str, current_user=Depends(get_current_user)):
        return await claim_offer(db, current_user.id, offer_id)

    # switch the offered booster on at once (needs no free slot)
    @r.post("/offers/{offer_id}/activate")
    async def post_activate_offer(offer_id: str, current_user=Depends(get_current_user)):
        return await activate_offer(db, current_user.id, offer_id)

    return r
