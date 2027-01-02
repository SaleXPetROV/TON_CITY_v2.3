"""H14. The city grows in blocks when the open lots are nearly sold out.

One block is a full copy of the 478-lot layout (4 districts, the same types and tiers in the same
proportions), placed to the right of the previous block. Copying the whole layout keeps the map
balance of every resource (H11) on any number of blocks.

A block opens when the owned share of all lots reaches `threshold_pct` (80% by default, the TZ range
is 80–85%). Owned lots are the demand signal: a block is added for players who actually bought, not
for a forecast. One block per `cooldown_hours`, at most `max_blocks` extra blocks. The settings live in
admin_settings {type: "city_expansion"}.

`plan_capacity` is the same rule without the clock: the simulation (tools/econ/gramcity) uses it to
project how many owners the current code can serve.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Off since the owner's decision of 1 Jan 2027: the map is finite, its lots open in waves (city_waves.py) and the admin
# is told when all of them are taken. admin_settings {type: "city_expansion", enabled: true} turns the blocks back on.
DEFAULTS: Dict[str, Any] = {"enabled": False, "threshold_pct": 80, "max_blocks": 100, "cooldown_hours": 24}
GAP = 2   # empty tiles between two blocks


def settings(doc: Dict[str, Any] | None = None) -> Dict[str, Any]:
    cfg = dict(DEFAULTS)
    for key, value in (doc or {}).items():
        if key not in DEFAULTS:
            continue
        if key == "enabled":
            cfg[key] = bool(value)
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if key == "threshold_pct" and 50 <= number <= 100:
            cfg[key] = number
        elif key == "max_blocks" and 0 <= number <= 1000:
            cfg[key] = int(number)
        elif key == "cooldown_hours" and 0 <= number <= 24 * 30:
            cfg[key] = number
    return cfg


def base_slots() -> int:
    from city_island import load_layout
    return len(load_layout()["slots"])


def should_open(owned: int, total: int, blocks: int, cfg: Dict[str, Any]) -> bool:
    return bool(cfg["enabled"]) and total > 0 and blocks < cfg["max_blocks"] \
        and owned * 100 >= total * cfg["threshold_pct"]


def plan_capacity(applicants: int, threshold_pct: float = DEFAULTS["threshold_pct"],
                  max_blocks: int = DEFAULTS["max_blocks"], slots: int | None = None) -> Dict[str, int]:
    """Applicants buy one lot each, one after another; a block opens whenever `should_open` says so."""
    slots = slots or base_slots()
    cfg = dict(DEFAULTS, enabled=True, threshold_pct=threshold_pct, max_blocks=max_blocks)
    blocks = 0
    while should_open(min(applicants, (blocks + 1) * slots), (blocks + 1) * slots, blocks, cfg):
        blocks += 1
    total = (blocks + 1) * slots
    return {"blocks": blocks, "slots": total, "served": min(applicants, total)}


def block_cells(block: int) -> Dict[str, List]:
    """Cells, districts and parks of extra block number `block` (1, 2, …) in the island schema."""
    from city_island import build_city_island, load_layout
    base = build_city_island()
    grid = load_layout()["grid"]
    shift = block * (grid + GAP)
    n_slots = len(base["cells"])
    n_districts = len(base["districts"])
    cells = []
    for cell in base["cells"]:
        c = dict(cell)
        c.update({"x": cell["x"] + shift, "slot_id": cell["slot_id"] + block * n_slots,
                  "district": cell["district"] + block * n_districts, "is_center": False,
                  "block": block, "base_slot_id": cell["slot_id"]})
        cells.append(c)
    districts = []
    for d in base["districts"]:
        cx, cy = d.get("center", [0, 0])
        districts.append({**d, "id": d["id"] + block * n_districts, "key": f"{d['key']}_{block}",
                          "name": f"Район {d['id'] + block * n_districts}", "center": [cx + shift, cy],
                          "block": block})
    parks = []
    for p in base["parks"]:
        x, y = (int(v) for v in str(p).split(","))
        parks.append(f"{x + shift},{y}")
    return {"cells": cells, "districts": districts, "parks": parks, "width": grid + shift}


async def status(db) -> Dict[str, Any]:
    cfg = settings(await db.admin_settings.find_one({"type": "city_expansion"}, {"_id": 0}))
    island = await db.islands.find_one({"id": "ton_island"}, {"_id": 0, "total_cells": 1, "expansion_blocks": 1,
                                                               "expanded_at": 1}) or {}
    total = int(island.get("total_cells") or 0)
    owned = await db.plots.count_documents({"island_id": "ton_island", "owner": {"$nin": [None, ""]},
                                            "archived": {"$ne": True}})
    blocks = int(island.get("expansion_blocks") or 0)
    return {"blocks": blocks, "total_cells": total, "owned_cells": owned,
            "occupancy_pct": round(owned * 100 / total, 2) if total else 0.0,
            "threshold_pct": cfg["threshold_pct"], "max_blocks": cfg["max_blocks"], "enabled": cfg["enabled"],
            "lots_until_next": max(0, -(-int(total * cfg["threshold_pct"]) // 100) - owned) if total else None,
            "expanded_at": island.get("expanded_at"), "cooldown_hours": cfg["cooldown_hours"]}


async def ensure_capacity(db, now: datetime | None = None) -> Dict[str, Any] | None:
    """Open one block if the rule says so. Idempotent: the island document is updated with a CAS on
    expansion_blocks, so parallel callers add at most one block per state."""
    now = now or datetime.now(timezone.utc)
    cfg = settings(await db.admin_settings.find_one({"type": "city_expansion"}, {"_id": 0}))
    state = await status(db)
    blocks = state["blocks"]
    if not should_open(state["owned_cells"], state["total_cells"], blocks, cfg):
        return None
    last = state.get("expanded_at")
    if last:
        try:
            last_at = datetime.fromisoformat(str(last))
            if last_at.tzinfo is None:
                last_at = last_at.replace(tzinfo=timezone.utc)
            if now - last_at < timedelta(hours=cfg["cooldown_hours"]):
                return None
        except ValueError:
            pass
    extra = block_cells(blocks + 1)
    result = await db.islands.update_one(
        {"id": "ton_island", "$or": [{"expansion_blocks": blocks}] + ([{"expansion_blocks": {"$exists": False}}]
                                                                       if blocks == 0 else [])},
        {"$push": {"cells": {"$each": extra["cells"]}, "districts": {"$each": extra["districts"]},
                   "parks": {"$each": extra["parks"]}},
         "$inc": {"total_cells": len(extra["cells"])},
         "$set": {"expansion_blocks": blocks + 1, "expanded_at": now.isoformat(), "width": extra["width"]}})
    if not result.modified_count:
        return None
    logger.info("city expansion: block %s opened (%s lots, occupancy %s%%)", blocks + 1, len(extra["cells"]),
                state["occupancy_pct"])
    return {"block": blocks + 1, "cells": len(extra["cells"]), "occupancy_pct": state["occupancy_pct"]}
