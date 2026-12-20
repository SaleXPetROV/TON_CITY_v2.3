"""Public lists of the map (GET /api/plots, GET /api/businesses) — ТЗ M19.

The lists used to return up to 10 000 FULL documents (a business's storage, its money and internal fields included).
Now:
  * a page is at most MAX_LIMIT rows (DEFAULT_LIMIT by default), the next page by `cursor` = the last id of the page
    (keyset pagination on the indexed `id`, no growing skip);
  * filters on indexed fields only: owner, zone, a window of the map (x/y);
  * the database returns only the whitelisted fields (projection), the reply is built from a whitelist (DTO) —
    balances, storage, device signals and operation ids are never public;
  * a page is cached in the process for CACHE_S seconds (the map is read by every visitor, it changes rarely).
"""
from typing import Any, Dict, Optional, Tuple

from core import ttl_cache

DEFAULT_LIMIT = 500
MAX_LIMIT = 1000
CACHE_S = 10.0
_CACHE = "public_catalog:"

PLOT_PROJECTION = {"_id": 0, "id": 1, "x": 1, "y": 1, "zone": 1, "owner": 1, "price": 1, "is_available": 1,
                   "is_rented": 1, "rent_price": 1, "business_id": 1}
BUSINESS_PROJECTION = {"_id": 0, "id": 1, "plot_id": 1, "owner": 1, "business_type": 1, "level": 1, "xp": 1,
                       "connected_businesses": 1, "is_active": 1, "building_progress": 1}
PLOT_OF_BUSINESS_PROJECTION = {"_id": 0, "id": 1, "x": 1, "y": 1, "zone": 1}

_indexed: set = set()


async def ensure_indexes(db) -> None:
    """Indexes of the public lists — created once per process and database (errors only skip an index)."""
    key = getattr(db, "name", None) or id(db)
    if key in _indexed:
        return
    for coll, keys in (("plots", [("id", 1)]), ("plots", [("owner", 1), ("id", 1)]), ("plots", [("zone", 1), ("id", 1)]),
                       ("plots", [("x", 1), ("y", 1)]), ("businesses", [("id", 1)]), ("businesses", [("plot_id", 1)]),
                       ("businesses", [("owner", 1), ("id", 1)])):
        try:
            await getattr(db, coll).create_index(keys)
        except Exception:  # noqa: BLE001 — an index with the same keys and other options already exists
            pass
    _indexed.add(key)


def page_limit(limit: Any) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        n = DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, n))


def with_cursor(flt: Dict[str, Any], cursor: Optional[str]) -> Dict[str, Any]:
    return {**flt, "id": {"$gt": str(cursor)}} if cursor else flt


async def page(db, coll: str, flt: Dict[str, Any], projection: Dict[str, Any], limit: int,
               cursor: Optional[str]) -> Tuple[list, Optional[str]]:
    """One page sorted by id + the cursor of the next page (None on the last page)."""
    rows = await getattr(db, coll).find(with_cursor(flt, cursor), projection).sort("id", 1).limit(limit + 1).to_list(limit + 1)
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, (str(rows[-1]["id"]) if more and rows else None)


async def cached(db, key: str, loader):
    return await ttl_cache.cached(_CACHE + key, CACHE_S, loader, owner=db)


def invalidate() -> None:
    ttl_cache.invalidate(_CACHE)
