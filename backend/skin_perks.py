"""Skin buffs: a skin GROUP may carry a buff («плюшка») that works for every player who OWNS the group.

The admin picks one of the effects tier-3 resources give (routes/buffs.RESOURCE_BUFFS) and writes its percent:
+% production, −% consumption / repair / trade fee / withdrawal fee / wear, +% chance of ×2 production.
The skin belongs to the PLAYER (users.available_skins), not to a business: the buff works on all his businesses
whether a business shows the skin or not, and for as long as he owns it.

How it reaches the game math: the buff is copied onto the owner as `users.skin_perks.<group_key>` in the same shape
as an active tier-3 buff ({effect_type, effect_value, expires_at, …}); core.effects.resource_buffs(user) returns the
tier-3 buffs plus these, and every place that applies tier-3 effects reads it (production tick, the business card,
repair, wear, sale tax, withdrawal fee). It is not a booster: it never takes one of the 2 booster slots.
The copies are kept right by sync_group (admin changes a perk), grant (a skin is given) and sync_all (startup —
also fixes players who got a skin before the group had a buff, however long ago they registered).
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
    "production_multiplier":     (+1, "Производство всех бизнесов, +%", "neuro_core"),
    "consumption_multiplier":    (-1, "Потребление ресурсов, −%", "bio_module"),
    "repair_cost_multiplier":    (-1, "Стоимость ремонта, −%", "gold_bill"),
    "trade_fee_multiplier":      (-1, "Налог с продаж на рынке, −%", "license_token"),
    "withdrawal_fee_multiplier": (-1, "Комиссия на вывод, −%", "gateway_code"),
    "wear_reduction":            (-1, "Скорость износа зданий, −%", "war_protocol"),
    "crit_chance_bonus":         (0, "Шанс ×2 производства, +%", "luck_chip"),
}
MAX_PCT = 50.0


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


def skin_buffs(user: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The skin buffs of a users doc, in the shape of active_resource_buffs entries (owned groups only)."""
    owned = set((user or {}).get("available_skins") or [])
    out = []
    for g, e in ((user or {}).get("skin_perks") or {}).items():
        if g in owned and isinstance(e, dict) and e.get("effect_type") in PERK_TYPES and e.get("effect_value") is not None:
            out.append({**e, "expires_at": NO_END})
    return out


async def _group_name(db, g: str) -> str:
    s = await db.business_skins.find_one({"group_key": g}, {"_id": 0, "group_name": 1})
    return (s or {}).get("group_name") or g


async def get_perks(db) -> Dict[str, Dict[str, Any]]:
    """group_key → {effect_type, pct}."""
    return {p["group_key"]: {"effect_type": p["effect_type"], "pct": p["pct"]}
            async for p in db[COLLECTION].find({}, {"_id": 0})}


async def sync_group(db, g: str) -> int:
    """Every owner of group `g` gets its current buff (or loses it); players who no longer own it lose it."""
    p = await db[COLLECTION].find_one({"group_key": g}, {"_id": 0})
    n = 0
    if p:
        e = _entry(g, p, await _group_name(db, g))
        n = (await db.users.update_many({"available_skins": g}, {"$set": {f"skin_perks.{g}": e}})).modified_count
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
    return await sync_group(db, g)


async def grant(db, uid: str, g: str) -> bool:
    """Give skin group `g` to player `uid` (an id, wallet or e-mail) together with its buff. True if newly given."""
    u = await db.users.find_one({"$or": [{"id": uid}, {"wallet_address": uid}, {"email": uid}]}, {"_id": 0, "id": 1})
    if not u or not u.get("id"):
        return False
    res = await db.users.update_one({"id": u["id"]}, {"$addToSet": {"available_skins": g}})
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
