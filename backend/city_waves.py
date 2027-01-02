"""Lots go on sale by themselves, 60 at a time, as the map fills up (owner's decision, 1 Jan 2027).

The next 60 lots open when 95% of the open ones are taken (bought or leased). Tier 1 goes first; when it runs out the
wave is filled with tier 2, then tier 3, until the map ends. Inside a tier the lots are spread evenly over business
types and districts. Admins are told when tier 2 and tier 3 first go on sale and when every lot of the map is taken.

A lot is on sale when it is in the active presale list (presale_gate.py is the only gate of buying), so opening a wave
means adding lots to that list: the map, the buy button and the newcomer guide need nothing else. Nothing starts before
the admin starts the sale: without an active presale, or while its countdown runs, no wave opens by itself.

    GET  /api/admin/city/waves          state for the admin panel
    PUT  /api/admin/city/waves          {"enabled": bool}
    POST /api/admin/city/waves/open     open the next wave now (also starts the sale on a new map)
"""
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

from core.admin_notice import tell_admins as tell

logger = logging.getLogger(__name__)

WAVE = 60
FILL_PCT = 95
MAP_ID = "ton_island"
SETTINGS = {"type": "city_waves"}


def _at(value) -> Optional[datetime]:
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def filled(taken: int, opened: int) -> bool:
    """95% of the open lots are taken. Nothing open yet → the first wave is due."""
    return taken * 100 >= opened * FILL_PCT


def pick(lots: List[Dict[str, Any]], opened: List[Dict[str, Any]], size: int = WAVE) -> List[Dict[str, Any]]:
    """The next wave. `lots` — closed lots that may go on sale, `opened` — lots already open (they count for evenness).
    Lot: {x, y, tier, type, district, slot}."""
    wave: List[Dict[str, Any]] = []
    for tier in sorted({lot["tier"] for lot in lots}):
        pool: Dict[Any, List] = {}
        for lot in sorted((c for c in lots if c["tier"] == tier), key=lambda c: c["slot"], reverse=True):
            pool.setdefault((lot["type"], lot["district"]), []).append(lot)
        same = [c for c in opened if c["tier"] == tier]
        types, districts = Counter(c["type"] for c in same), Counter(c["district"] for c in same)
        pairs = Counter((c["type"], c["district"]) for c in same)
        while pool and len(wave) < size:
            key = min(pool, key=lambda k: (types[k[0]], districts[k[1]], pairs[k], pool[k][-1]["slot"]))
            wave.append(pool[key].pop())
            if not pool[key]:
                del pool[key]
            types[key[0]] += 1
            districts[key[1]] += 1
            pairs[key] += 1
    return wave


async def survey(db) -> Dict[str, Any]:
    """The map as it is now: every sellable lot with `open` (on sale or already owned) and `taken`."""
    from city_districts import get_config
    from city_island import ensure_island
    from map_config import CITY_BUSINESSES
    presale = await db.admin_settings.find_one({"type": "presale"}) or {}
    island = await ensure_island(db)
    zones = (await db.admin_settings.find_one({"type": "trading_schedule"}) or {}).get("zones") or {}
    unlocked = (await get_config(db))["unlocked"]
    listed = {(p.get("x"), p.get("y")): p.get("business_type") for p in presale.get("selected_plots") or []}
    taken = {(p["x"], p["y"]) async for p in db.plots.find(
        {"island_id": MAP_ID, "owner": {"$type": "string"}, "archived": {"$ne": True}}, {"_id": 0, "x": 1, "y": 1})}
    now = datetime.now(timezone.utc)
    lots = []
    for c in island["cells"]:
        kind, xy = c.get("pre_business"), (c["x"], c["y"])
        if c.get("is_empty") or kind not in CITY_BUSINESSES:
            continue
        starts = _at(zones[c["zone"]]) if zones.get(c.get("zone")) else None
        later = bool(starts and starts > now)
        closed = unlocked.get(str(c.get("district")), True) is False or later
        # a lot the admin closed is out of the count until it can be bought; an owned one always counts
        lots.append({"x": c["x"], "y": c["y"], "tier": CITY_BUSINESSES[kind].get("tier", 1), "type": kind,
                     "district": c.get("district"), "slot": c.get("slot_id") or 0, "taken": xy in taken,
                     "blocked": closed, "later": later, "open": xy in taken or (listed.get(xy) == kind and not closed),
                     "listed": listed.get(xy) == kind})
    starts = _at(presale["opens_at"]) if presale.get("opens_at") else None
    return {"lots": lots, "presale": presale, "on_sale": bool(presale.get("active")) and not (starts and starts > now)}


async def _open_wave(db, state, reason: str, start: bool = False) -> Optional[List[Dict[str, Any]]]:
    """Put the next lots on sale. Only if the list has not changed since `state` was read (two workers, an admin's own
    selection): the loser does nothing and the next check looks again."""
    presale = state["presale"]
    lots = state["lots"]
    # a tier whose sales start at a later date is waited for, the next tier does not jump the queue
    last = min((c["tier"] for c in lots if c["later"] and not c["taken"]), default=99)
    wave = pick([c for c in lots if not (c["open"] or c["listed"] or c["blocked"]) and c["tier"] <= last],
                [c for c in lots if c["open"]])
    if not wave:
        return None
    now = datetime.now(timezone.utc).isoformat()
    rows = [{"x": c["x"], "y": c["y"], "business_type": c["type"], "district": c["district"]} for c in wave]
    changes: Dict[str, Any] = {"updated_at": now}
    if start:
        changes.update(active=True, approved_at=now, opens_at=None, map_id=MAP_ID)
        if not presale.get("unavailable_label"):
            changes["unavailable_label"] = "unavailable"
    if not presale:
        await db.admin_settings.update_one({"type": "presale"}, {"$setOnInsert": {"type": "presale"}}, upsert=True)
    same = {"type": "presale", "updated_at": presale.get("updated_at")}
    if not start:
        same["active"] = True
    done = await db.admin_settings.update_one(same, {"$push": {"selected_plots": {"$each": rows}}, "$set": changes})
    if not done.modified_count:
        return None
    for c in wave:                                         # the wave is part of the picture the notices are made from
        c["open"] = c["listed"] = True
    tiers = Counter(c["tier"] for c in wave)
    await db.admin_settings.update_one(SETTINGS, {"$push": {"log": {"$each": [
        {"at": now, "lots": len(wave), "tiers": {str(t): n for t, n in sorted(tiers.items())}, "reason": reason}],
        "$slice": -50}}}, upsert=True)
    from core.ttl_cache import invalidate
    invalidate("presale:free_open")
    logger.info("city wave opened: %s lots %s (%s)", len(wave), dict(tiers), reason)
    return wave


async def check(db) -> Dict[str, Any]:
    """Open the next wave if it is due and tell the admins what has to be told. Safe to call at any moment."""
    cfg = await db.admin_settings.find_one(SETTINGS) or {}
    state = await survey(db)
    opened = None
    if cfg.get("enabled", True) and state["on_sale"] and (state["presale"].get("map_id") or MAP_ID) == MAP_ID:
        live = [c for c in state["lots"] if c["open"]]
        if filled(sum(c["taken"] for c in live), len(live)):
            opened = await _open_wave(db, state, "auto")
    await _tell_admins(db, state)
    return {"opened": len(opened or [])}


async def _tell_admins(db, state) -> None:
    """Each event once: the mark is set first, whoever sets it sends the message."""
    lots = state["lots"]
    if not lots:
        return
    taken = sum(c["taken"] for c in lots)
    if state["on_sale"]:
        for tier, name in ((2, "второго"), (3, "третьего")):
            on_sale = [c for c in lots if c["tier"] == tier and c["open"]]
            if on_sale and await _mark(db, f"tier{tier}"):
                free = sum(not c["taken"] for c in on_sale)
                await tell(db, f"Открыты бизнесы {name} эшелона",
                           f"Начались продажи бизнесов {name} эшелона. Открыто: {len(on_sale)}, свободно: {free}. "
                           f"На карте занято {taken} участков из {len(lots)}.")
    if taken == len(lots):
        if await _mark(db, "full"):
            await tell(db, "Карта заполнена", f"Заняты все участки карты: {taken} из {len(lots)}. Свободных мест больше нет.")
    elif not filled(taken, len(lots)):                     # a lease that ends for an hour does not count as news
        await db.admin_settings.update_one(SETTINGS, {"$unset": {"told.full": ""}})


async def _mark(db, event: str) -> bool:
    await db.admin_settings.update_one(SETTINGS, {"$setOnInsert": SETTINGS}, upsert=True)
    done = await db.admin_settings.update_one({**SETTINGS, f"told.{event}": {"$exists": False}},
                                              {"$set": {f"told.{event}": datetime.now(timezone.utc).isoformat()}})
    return bool(done.modified_count)


def create_city_waves_router(db, get_current_admin) -> APIRouter:
    r = APIRouter()

    async def view():
        cfg = await db.admin_settings.find_one(SETTINGS) or {}
        state = await survey(db)
        lots = state["lots"]
        live = [c for c in lots if c["open"]]
        taken = sum(c["taken"] for c in live)
        due = -(-len(live) * FILL_PCT // 100)
        return {"enabled": cfg.get("enabled", True), "active": bool(state["presale"].get("active")),
                "waiting": bool(state["presale"].get("active")) and not state["on_sale"], "total": len(lots),
                "open": len(live), "taken": taken, "left_to_next": max(0, due - taken),
                "closed": sum(not c["open"] and not c["blocked"] and not c["listed"] for c in lots),
                "blocked": sum(c["blocked"] and not c["taken"] for c in lots), "wave": WAVE, "fill_pct": FILL_PCT,
                "tiers": [{"tier": t, "total": sum(c["tier"] == t for c in lots),
                           "open": sum(c["tier"] == t for c in live),
                           "taken": sum(c["tier"] == t and c["taken"] for c in live)} for t in (1, 2, 3)],
                "log": (cfg.get("log") or [])[::-1][:10]}

    @r.get("/api/admin/city/waves")
    async def r_view(_=Depends(get_current_admin)):
        return await view()

    @r.put("/api/admin/city/waves")
    async def r_set(body: Dict[str, Any], _=Depends(get_current_admin)):
        if not isinstance(body.get("enabled"), bool):
            raise HTTPException(status_code=400, detail="enabled must be true or false")
        await db.admin_settings.update_one(SETTINGS, {"$set": {"enabled": body["enabled"]}}, upsert=True)
        if body["enabled"]:
            await check(db)
        return await view()

    @r.post("/api/admin/city/waves/open")
    async def r_open(_=Depends(get_current_admin)):
        state = await survey(db)
        start = not state["presale"].get("active")          # a running countdown keeps its date
        if not await _open_wave(db, state, "admin", start):
            raise HTTPException(status_code=409, detail="Открывать нечего: все доступные участки уже в продаже")
        await _tell_admins(db, {**state, "on_sale": state["on_sale"] or start})
        return await view()

    return r
