"""ONE rule for a player's warehouse.

Before this module the same calculation lived in five places (the
/my/businesses summary, /market/buy + manual collect, the admin buyout, the
economic tick and the trash pile) and they had drifted apart: some counted
resources listed on the market, some applied the storage buff, some did not.
That is how "businesses keep producing over a full warehouse" happened. Every
caller now goes through the functions below.

The rule
--------
used     = weighted personal resources (floored per resource)
         + weighted resources locked in the player's ACTIVE market listings
capacity = sum over the player's businesses of storage.capacity × the
           business's storage_multiplier buff
         = PERSONAL_WAREHOUSE_CAPACITY (50) if that sum is 0 (no business,
           or legacy businesses without storage)
full     = capacity > 0 and used >= capacity
free     = max(0, capacity - used)

Weights come from business_config.get_warehouse_weight (tier 1 = 1, tier 2 =
5, tier 3 = 20). Business storage.items are NOT counted: they are already part
of user.resources.

Pure helpers (no DB) are exported for the economic tick, which preloads
everything in bulk and must not do per-player queries.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from business_config import get_warehouse_weight

PERSONAL_WAREHOUSE_CAPACITY = 50


# ───────────────────────────── pure helpers ─────────────────────────────
def used_by_resources(resources: Optional[Dict[str, Any]]) -> int:
    """Weighted space taken by a resources dict (floored per resource)."""
    total = 0
    for res, v in (resources or {}).items():
        try:
            n = int(float(v or 0))
        except (TypeError, ValueError):
            continue
        if n > 0:
            total += n * get_warehouse_weight(res)
    return total


def used_by_listing(listing: Dict[str, Any]) -> int:
    """Weighted space a single market listing keeps occupied."""
    res = listing.get("resource_type")
    try:
        amt = int(listing.get("amount") or 0)
    except (TypeError, ValueError):
        amt = 0
    if not res or amt <= 0:
        return 0
    return amt * get_warehouse_weight(res)


def business_capacity(business: Dict[str, Any], buff: Optional[Dict[str, Any]] = None) -> int:
    """storage.capacity of one business, with its storage_multiplier buff applied."""
    cap = (business.get("storage") or {}).get("capacity", 0) or 0
    try:
        cap = int(cap)
    except (TypeError, ValueError):
        cap = 0
    if cap <= 0 and business.get("business_type"):
        # an old record without its storage size (e.g. bought on the marketplace): the size of its type and level,
        # not «no storage» — that made the whole warehouse 50 and stopped the business as «full»
        try:
            from business_config import get_storage_capacity
            cap = int(get_storage_capacity(business["business_type"], int(business.get("level") or 0)) or 0)
        except Exception:  # noqa: BLE001
            cap = 0
    if buff:
        from game_systems import buff_multiplier
        mult = buff_multiplier(buff, "storage_multiplier", 1.0)
        if mult != 1.0:
            cap = int(cap * mult)
    return cap


def city_pass_storage_mult(user_doc: Dict[str, Any]) -> float:
    """The City Pass Premium warehouse multiplier (city_pass.py sets user.city_pass_storage {until, mult})."""
    cps = (user_doc or {}).get("city_pass_storage") or {}
    try:
        mult = float(cps.get("mult") or 1.0)
    except (TypeError, ValueError):
        return 1.0
    if mult <= 1.0 or not cps.get("until"):
        return 1.0
    from datetime import datetime, timezone
    from core.dtutils import to_aware
    until = to_aware(cps["until"])
    return mult if until and until > datetime.now(timezone.utc) else 1.0


def total_capacity(businesses: Iterable[Dict[str, Any]], buff_map: Optional[Dict[str, Dict]] = None,
                   user_doc: Optional[Dict[str, Any]] = None) -> int:
    """Capacity of a player's whole warehouse (50 if they own no business).
    `user_doc` adds the player's alliance level bonus (warehouse +5 %) and the City Pass Premium warehouse
    (×2 by default, until the end of the season the premium was taken in: user.city_pass_storage)."""
    bizs = list(businesses or [])
    buff_map = buff_map or {}
    cap = sum(business_capacity(b, buff_map.get(b.get("id"))) for b in bizs)
    if cap > 0 and user_doc:
        try:
            mult = float(((user_doc.get("alliance_effects") or {}).get("storage_multiplier")) or 1.0)
            if mult != 1.0:
                cap = int(cap * mult)
        except (TypeError, ValueError):
            pass
    # A player always has at least the personal 50-slot warehouse — also when
    # their businesses report no storage (legacy docs). This is what the UI
    # has always shown; the other copies of this rule disagreed (0 / never full).
    cap = cap if cap > 0 else PERSONAL_WAREHOUSE_CAPACITY
    return int(cap * city_pass_storage_mult(user_doc)) if user_doc else cap


def state(used: int, capacity: int) -> Dict[str, Any]:
    used, capacity = int(used), int(capacity)
    return {
        "used": used,
        "capacity": capacity,
        "free": max(0, capacity - used),
        "full": capacity > 0 and used >= capacity,
    }


# ───────────────────────────── DB helpers ─────────────────────────────
async def listed_used(db, user_doc: Dict[str, Any]) -> int:
    """Weighted space locked in the player's active market listings."""
    conds = []
    if user_doc.get("id"):
        conds.append({"seller_id": user_doc["id"]})
    if user_doc.get("email"):
        conds.append({"seller_email": user_doc["email"]})
    if not conds:
        return 0
    total = 0
    async for lst in db.market_listings.find(
        {"$or": conds, "status": "active"}, {"_id": 0, "resource_type": 1, "amount": 1}
    ):
        total += used_by_listing(lst)
    return total


async def buff_map_for(db, businesses: Iterable[Dict[str, Any]]) -> Dict[str, Dict]:
    """{business_id: active buff} — contract buff or patron buff (resolve_business_buff)."""
    from game_systems import resolve_business_buff
    businesses = list(businesses)
    contract_ids, patron_ids = ({b[f] for b in businesses if b.get(f)} for f in ("contract_id", "patron_id"))
    contracts = {c["id"]: c for c in await db.contracts.find(
        {"id": {"$in": list(contract_ids)}, "status": "active"}, {"_id": 0}).to_list(None)} if contract_ids else {}
    patrons = {p["id"]: p for p in await db.businesses.find(
        {"id": {"$in": list(patron_ids)}}, {"_id": 0}).to_list(None)} if patron_ids else {}
    out: Dict[str, Dict] = {}
    for biz in businesses:
        buff = resolve_business_buff(biz, contracts.get(biz.get("contract_id")), patrons.get(biz.get("patron_id")))
        if buff:
            out[biz.get("id")] = buff
    return out


async def user_businesses(db, user_doc: Dict[str, Any]) -> list:
    from core.helpers import resolve_owner_keys, owner_businesses_query
    keys = await resolve_owner_keys(db, user_doc.get("id"))
    return await db.businesses.find(owner_businesses_query(keys), {"_id": 0}).to_list(1000)


async def user_warehouse(db, user_doc: Dict[str, Any], *,
                         businesses: Optional[list] = None,
                         buff_map: Optional[Dict[str, Dict]] = None) -> Dict[str, Any]:
    """Full warehouse state of one player: used / capacity / free / full.

    Pass `businesses` / `buff_map` when the caller already loaded them (saves
    queries); otherwise they are fetched.
    """
    if not user_doc:
        return state(0, 0)
    if businesses is None:
        businesses = await user_businesses(db, user_doc)
    if buff_map is None:
        buff_map = await buff_map_for(db, businesses)
    used = used_by_resources(user_doc.get("resources")) + await listed_used(db, user_doc)
    return state(used, total_capacity(businesses, buff_map, user_doc))


async def room_for(db, user_doc: Dict[str, Any], resource: str, *, state_: Optional[Dict[str, Any]] = None) -> float:
    """How many units of `resource` still fit into the player's warehouse (may be fractional, never negative).
    EVERY path that GIVES a player resources (contracts, tenders, rewards, purchases) must respect it — a warehouse
    never goes over its capacity."""
    if not user_doc:
        return 0.0
    st = state_ or await user_warehouse(db, user_doc)
    w = get_warehouse_weight(resource) or 1
    return max(0.0, st["free"] / w)


async def fits(db, user_doc: Dict[str, Any], resources: Dict[str, Any]) -> Dict[str, Any]:
    """{ok, need, free, state}: do these resources fit into the warehouse all together?"""
    st = await user_warehouse(db, user_doc)
    need = 0
    for res, v in (resources or {}).items():
        try:
            n = float(v or 0)
        except (TypeError, ValueError):
            continue
        if n > 0:
            import math
            need += math.ceil(n) * (get_warehouse_weight(res) or 1)
    return {"ok": need <= st["free"], "need": need, "free": st["free"], "state": st}
