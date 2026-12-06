"""Skin buffs: a skin GROUP may carry a buff («плюшка») for the players who OWN the group.

The admin picks one of the effects tier-3 resources give (routes/buffs.RESOURCE_BUFFS) and writes its percent:
+% production, −% consumption / repair / trade fee / withdrawal fee / wear, +% chance of ×2 production.
The skin belongs to the PLAYER (users.available_skins). A skin WITH a buff stands on one of his businesses at a time
(owner, 6 Dec 2026): putting it on another business takes it off the first (routes/skins.apply_skin), and
`users.skin_on.<group_key>` = the id of the business it stands on.
  • a business buff (production, consumption, repair, wear, ×2 chance) works only on that business;
  • an account buff (sale tax, withdrawal fee — ACCOUNT_TYPES) works on the whole account while the skin stands on
    one of his businesses.
A skin that is not on any business gives nothing.

How it reaches the game math: the buff is copied onto the owner as `users.skin_perks.<group_key>` in the same shape
as an active tier-3 buff ({effect_type, effect_value, expires_at, …}); core.effects.resource_buffs(user) returns the
tier-3 buffs plus these, and every place that applies tier-3 effects reads it (production tick, the business card,
repair, wear, sale tax, withdrawal fee). It is not a booster: it never takes one of the 2 booster slots.
The copies are kept right by sync_group (admin changes a perk), grant (a skin is given) and sync_all (startup —
also fixes players who got a skin before the group had a buff, however long ago they registered).
place_group (in sync_group) gives `skin_on` to owners who wore a buffed skin before this rule, or on several businesses
when the admin added the buff: it stays on one of them (a rented one, else the highest level) and leaves the others.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

COLLECTION = "skin_group_perks"
NO_END = "2999-12-31T00:00:00+00:00"      # «while the player owns the skin» (readers skip buffs without an end)

# effect_type → (direction, Russian label for the admin, the tier-3 resource that gives the same effect)
#   +1: the percent raises the value (×1.10), −1: lowers it (×0.90), 0: a chance (+10 % → 0.10)
PERK_TYPES: Dict[str, tuple] = {
    "production_multiplier":     (+1, "Производство бизнеса со скином, +%", "neuro_core"),
    "consumption_multiplier":    (-1, "Потребление ресурсов бизнеса со скином, −%", "bio_module"),
    "repair_cost_multiplier":    (-1, "Стоимость ремонта бизнеса со скином, −%", "gold_bill"),
    "trade_fee_multiplier":      (-1, "Налог с продаж на рынке (весь счёт, пока скин стоит), −%", "license_token"),
    "withdrawal_fee_multiplier": (-1, "Комиссия на вывод (весь счёт, пока скин стоит), −%", "gateway_code"),
    "wear_reduction":            (-1, "Износ бизнеса со скином, −%", "war_protocol"),
    "crit_chance_bonus":         (0, "Шанс ×2 производства бизнеса со скином, +%", "luck_chip"),
}
MAX_PCT = 50.0
ACCOUNT_TYPES = {"trade_fee_multiplier", "withdrawal_fee_multiplier"}   # no business of their own: the whole account


PREVIEW_TYPES = ("gram_bank", "bank")      # a collection is shown by its Gram Bank (owner, 6 Dec 2026)


def preview_rank(skin: Dict[str, Any]) -> tuple:
    """Lower = better picture of a collection: the Gram Bank first, then «any level» (0) over a level-only one.
    One rule for every screen that shows a collection by one picture (season prizes, the admin's collections)."""
    return (0 if skin.get("business_type") in PREVIEW_TYPES else 1, 0 if int(skin.get("level") or 0) == 0 else 1)


def perk_value(effect_type: str, pct: float) -> float:
    """The admin's percent as the effect value the game math uses (10 → 1.10 / 0.90 / 0.10)."""
    d = PERK_TYPES[effect_type][0]
    p = float(pct) / 100.0
    return round(p if d == 0 else 1.0 + d * p, 6)


def clean_perk(effect_type: Any, pct: Any) -> Dict[str, Any]:
    """Validated {effect_type, pct}; ValueError with a Russian message for the admin."""
    if effect_type not in PERK_TYPES:
        raise ValueError("Неизвестный тип баффа")
    try:
        pct = round(float(pct), 2)
    except (TypeError, ValueError):
        raise ValueError("Процент — число")
    if not 0 < pct <= MAX_PCT:
        raise ValueError(f"Процент — от 0,01 до {MAX_PCT:g}")
    return {"effect_type": effect_type, "pct": pct}


def _entry(group_key: str, perk: Dict[str, Any], name: str = "") -> Dict[str, Any]:
    return {"resource_id": f"skin:{group_key}", "group_key": group_key, "effect_type": perk["effect_type"],
            "effect_value": perk_value(perk["effect_type"], perk["pct"]), "pct": perk["pct"],
            "buff_name": name or group_key, "expires_at": NO_END, "source": "skin"}


def holds_skin(user: Optional[Dict[str, Any]], business: Optional[Dict[str, Any]]) -> bool:
    """Does one of the owner's skins stand on this business (users.skin_on.<its skin group> is this business)?"""
    g = (business or {}).get("skin_group")
    return bool(g) and ((user or {}).get("skin_on") or {}).get(g) == business.get("id")


def buff_key(owner: Any, user: Optional[Dict[str, Any]], business: Optional[Dict[str, Any]]) -> tuple:
    """Cache key of the owner's buffs as one business sees them: its own key only when a skin stands on it."""
    return (owner, business.get("id") if holds_skin(user, business) else None)


def _owned_perks(user: Optional[Dict[str, Any]]):
    owned = set((user or {}).get("available_skins") or [])
    for g, e in ((user or {}).get("skin_perks") or {}).items():
        if g in owned and isinstance(e, dict) and e.get("effect_type") in PERK_TYPES and e.get("effect_value") is not None:
            yield g, e


def account_skin_business_ids(user: Optional[Dict[str, Any]]) -> List[str]:
    """The businesses an account buff (sale tax, withdrawal) stands on: the caller checks they still wear the skin
    and passes them to skin_buffs as `wearing`."""
    on = (user or {}).get("skin_on") or {}
    return [on[g] for g, e in _owned_perks(user) if e["effect_type"] in ACCOUNT_TYPES and on.get(g)]


def skin_buffs(user: Optional[Dict[str, Any]], business: Optional[Dict[str, Any]] = None,
               wearing: Optional[set] = None) -> List[Dict[str, Any]]:
    """The skin buffs of a users doc, in the shape of active_resource_buffs entries.
    business — business buffs come only for the business the skin stands on.
    wearing — {(business_id, group_key)} of the businesses from account_skin_business_ids that still wear the skin:
    account buffs come only when it is given (a sold or reskinned business gives nothing)."""
    on = (user or {}).get("skin_on") or {}
    out = []
    for g, e in _owned_perks(user):
        if e["effect_type"] in ACCOUNT_TYPES:
            ok = wearing is not None and (on.get(g), g) in wearing
        else:
            ok = business is not None and business.get("skin_group") == g and holds_skin(user, business)
        if ok:
            out.append({**e, "expires_at": NO_END})
    return out


def skin_mult(user: Optional[Dict[str, Any]], business: Optional[Dict[str, Any]], effect_type: str) -> float:
    """The multiplier the skin standing on `business` gives for one business effect (1.0 when none) — for readers
    that count the owner's buffs once and the business's own skin on top."""
    m = 1.0
    for b in skin_buffs(user, business):
        if b["effect_type"] == effect_type:
            m *= float(b["effect_value"])
    return m


async def stand(db, owner_keys: List[str], g: str, business_id: str) -> List[str]:
    """The one-business rule of a buffed skin: group `g` leaves the owner's other businesses (not rented: a rented
    business keeps its skin). Returns the ids it left. The caller sets users.skin_on.<g> = business_id."""
    from core.helpers import owner_businesses_query
    q = {**owner_businesses_query(owner_keys), "id": {"$ne": business_id}, "skin_group": g, "rental_id": {"$in": [None, ""]}}
    ids = [b["id"] async for b in db.businesses.find(q, {"_id": 0, "id": 1})]
    if ids:
        await db.businesses.update_many({"id": {"$in": ids}}, {"$unset": {"skin_group": ""}})
    return ids


async def _group_name(db, g: str) -> str:
    s = await db.business_skins.find_one({"group_key": g}, {"_id": 0, "group_name": 1})
    return (s or {}).get("group_name") or g


async def get_perks(db) -> Dict[str, Dict[str, Any]]:
    """group_key → {effect_type, pct}."""
    return {p["group_key"]: {"effect_type": p["effect_type"], "pct": p["pct"]}
            async for p in db[COLLECTION].find({}, {"_id": 0})}


async def place_group(db, g: str) -> None:
    """Owners of buffed group `g` without `skin_on.<g>` yet (it wore the skin before the one-business rule, or the
    admin just gave the group a buff): the skin stays on ONE business already wearing it — a rented one (its skin
    cannot change), else the highest level — and leaves his other ones (stand). Owners not wearing it anywhere get ""
    (checked: not looked at again on every start)."""
    from core.helpers import resolve_owner_keys, owner_businesses_query
    async for u in db.users.find({"available_skins": g, f"skin_on.{g}": {"$exists": False}}, {"_id": 0, "id": 1}):
        if not u.get("id"):
            continue
        keys = await resolve_owner_keys(db, u["id"])
        on = await db.businesses.find({**owner_businesses_query(keys), "skin_group": g},
                                      {"_id": 0, "id": 1, "level": 1, "rental_id": 1}).to_list(1000)
        keep = max(on, key=lambda b: (bool(b.get("rental_id")), int(b.get("level") or 0)), default=None)
        if keep:
            await stand(db, keys, g, keep["id"])
        await db.users.update_one({"id": u["id"]}, {"$set": {f"skin_on.{g}": keep["id"] if keep else ""}})


async def sync_group(db, g: str) -> int:
    """Every owner of group `g` gets its current buff (or loses it); players who no longer own it lose it."""
    p = await db[COLLECTION].find_one({"group_key": g}, {"_id": 0})
    n = 0
    if p:
        e = _entry(g, p, await _group_name(db, g))
        n = (await db.users.update_many({"available_skins": g}, {"$set": {f"skin_perks.{g}": e}})).modified_count
        await place_group(db, g)
    else:
        n = (await db.users.update_many({f"skin_perks.{g}": {"$exists": True}}, {"$unset": {f"skin_perks.{g}": ""}})).modified_count
    await db.users.update_many({f"skin_perks.{g}": {"$exists": True}, "available_skins": {"$ne": g}},
                               {"$unset": {f"skin_perks.{g}": ""}})
    return n


async def sync_all(db) -> int:
    """All groups with a buff (startup): legacy owners and skins given by older code get it too."""
    n = 0
    perks = await get_perks(db)
    for g in perks:
        n += await sync_group(db, g)
    async for u in db.users.find({"skin_perks": {"$exists": True, "$ne": {}}}, {"_id": 0, "id": 1, "skin_perks": 1}):
        gone = [g for g in (u.get("skin_perks") or {}) if g not in perks]
        if gone and u.get("id"):
            await db.users.update_one({"id": u["id"]}, {"$unset": {f"skin_perks.{g}": "" for g in gone}})
    return n


async def set_perk(db, g: str, effect_type: str, pct: float) -> Dict[str, Any]:
    perk = clean_perk(effect_type, pct)
    await db[COLLECTION].update_one({"group_key": g}, {"$set": {"group_key": g, **perk,
                                                              "updated_at": datetime.now(timezone.utc).isoformat()}},
                                    upsert=True)
    owners = await sync_group(db, g)
    return {**perk, "group_key": g, "owners_updated": owners}


async def clear_perk(db, g: str) -> int:
    await db[COLLECTION].delete_one({"group_key": g})
    # no buff: the skin may stand on any number of businesses again; a later buff places it anew (place_group)
    await db.users.update_many({f"skin_on.{g}": {"$exists": True}}, {"$unset": {f"skin_on.{g}": ""}})
    return await sync_group(db, g)


async def grant(db, uid: str, g: str) -> bool:
    """Give skin group `g` to player `uid` (an id, wallet or e-mail) together with its buff. True if newly given."""
    u = await db.users.find_one({"$or": [{"id": uid}, {"wallet_address": uid}, {"email": uid}]}, {"_id": 0, "id": 1})
    if not u or not u.get("id"):
        return False
    res = await db.users.update_one({"id": u["id"]}, {"$addToSet": {"available_skins": g}})
    await db.users.update_one({"id": u["id"], f"skin_on.{g}": {"$exists": False}}, {"$set": {f"skin_on.{g}": ""}})
    p = await db[COLLECTION].find_one({"group_key": g}, {"_id": 0})
    if p:
        await db.users.update_one({"id": u["id"]}, {"$set": {f"skin_perks.{g}": _entry(g, p, await _group_name(db, g))}})
    return bool(res.modified_count)


async def after_skins_given(db, uid: str, groups: List[str]) -> None:
    """Old code that adds groups to available_skins directly (partner quests): copy their buffs too."""
    perks = await get_perks(db)
    sets = {}
    for g in groups or []:
        if g in perks:
            sets[f"skin_perks.{g}"] = _entry(g, perks[g], await _group_name(db, g))
    if sets:
        await db.users.update_one({"$or": [{"id": uid}, {"wallet_address": uid}, {"email": uid}]}, {"$set": sets})
