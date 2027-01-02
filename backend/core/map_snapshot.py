"""The whole map (GET /api/island), prepared once and given to everybody.

The answer is the same for all players, so it is built at most a few times a second per process however many players
open the map: three reads, one JSON, one gzip. Requests only hand out ready bytes — without a single database call.

  * up to FRESH_S old — given out as it is; up to STALE_S — given out while a new one is being built;
  * `fresh` (the player has just changed something on the map) — waits for a build that started after the request;
  * `since=<version>` (the page already has a version) — only the lots that differ: nothing at all most of the time.

The version is a hash of the content, so all processes of the server call the same map by the same name. Each tells the
others what has changed in its new version: the page's next request may be answered by any of them.
"""
import asyncio
import gzip
import hashlib
import json
import logging
import math
import time
from collections import OrderedDict
from typing import Any, Dict, Optional

from fastapi.encoders import jsonable_encoder

from business_config import get_production
from city_island import ensure_island
from core import bus
from core.helpers import find_owners, resolve_business_config
from core.plots import prefer_owned

logger = logging.getLogger(__name__)

FRESH_S, STALE_S = 3.0, 15.0
GAP_S = 0.2                    # between two builds, however many players ask for a fresh map
KEEP_VERSIONS = 150            # versions a page may be brought up to date from without the whole map (of all processes)
MAX_DELTA = 200                # more changed lots than this: the whole map is not much bigger

# What the whole map needs of a plot and of a business (it is the heaviest answer of the game: 478 lots at once)
MAP_PLOT = {"_id": 0, "x": 1, "y": 1, "owner": 1, "owner_username": 1, "owner_avatar": 1}
MAP_BUSINESS = {"_id": 0, **dict.fromkeys(("x", "y", "id", "business_type", "level", "skin_group", "durability",
                                           "shift_ends_at", "work_status_reason", "is_zero_business"), 1)}


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=jsonable_encoder)


def _durability(value: Any) -> Any:
    """In tenths, rounded up: the map shows a state, not the last digit — and it changes only when that is visible."""
    return math.ceil(value * 10) / 10 if isinstance(value, (int, float)) and math.isfinite(value) else value


def _avatar(value: Any) -> Any:
    """Uploaded pictures live in the user record as data: text (≈10–20 KB each); the map doesn't draw them, the
    window of a lot gets its owner's picture from /island/cell."""
    return None if isinstance(value, str) and value.startswith("data:") else value


async def read_map(db) -> Dict[str, Any]:
    """The island with its owners and businesses, as the page expects it."""
    # The game runs on the NEW city map: if the database still has the old island,
    # switch right now (once, locked across processes) before answering.
    try:
        from city_switch import ensure_new_city_map
        await ensure_new_city_map(db)
    except Exception as e:
        logger.error(f"city map switch: {e}")
    island, plots, businesses = await asyncio.gather(
        ensure_island(db),
        db.plots.find({"island_id": "ton_island", "archived": {"$ne": True}}, MAP_PLOT).to_list(None),
        db.businesses.find({"island_id": "ton_island"}, MAP_BUSINESS).to_list(None))
    plots_map = prefer_owned(plots)                         # a cell with 2 records: the owned one wins
    businesses_map = {(b["x"], b["y"]): b for b in businesses}
    cells = island.get("cells", [])
    on_map = {(c["x"], c["y"]) for c in cells}
    owners = await find_owners(db, [p.get("owner") for xy, p in plots_map.items() if xy in on_map],
                               {"avatar": 1, "alliance_tag": 1}, fields=("id", "wallet_address"))
    for cell in cells:
        xy = (cell["x"], cell["y"])
        plot = plots_map.get(xy)
        if plot:
            cell["owner"] = plot.get("owner")
            # ALWAYS the CURRENT name from the user record (a player who renames himself shows the new name);
            # the name stored with the plot is only the fallback
            user = owners.get(plot.get("owner")) or {}
            cell["owner_username"] = user.get("username") or plot.get("owner_username")
            cell["owner_avatar"] = _avatar(user.get("avatar") if user else plot.get("owner_avatar"))
            cell["owner_alliance_tag"] = user.get("alliance_tag")
        business = businesses_map.get(xy)
        if business:
            kind, level = business.get("business_type", ""), business.get("level", 1)
            config = resolve_business_config(kind)
            cell["business"] = {
                "id": business.get("id"), "type": kind, "level": level,
                "tier": config.get("tier", 1), "icon": config.get("icon", "🏢"), "produces": config.get("produces"),
                "base_production": get_production(kind, level),
                "skin_group": business.get("skin_group") or "standard",
                # state for the owner's status icons on the map
                "durability": _durability(business.get("durability", 100)),
                "shift_ends_at": business.get("shift_ends_at"),
                "work_status_reason": business.get("work_status_reason"),
                "is_zero_business": bool(business.get("is_zero_business")),
            }
    owned = sum(1 for c in cells if c.get("owner"))
    island["stats"] = {"total_cells": len(cells), "owned_cells": owned, "available_cells": len(cells) - owned,
                       "businesses": sum(1 for c in cells if c.get("business"))}
    return island


def _changed(old: Dict[str, str], new: Dict[str, str]) -> Dict[str, str]:
    return {lot: text for lot, text in new.items() if old.get(lot) != text}


class Snapshot:
    __slots__ = ("version", "base", "cells", "stats", "body", "packed", "started", "asked")

    def __init__(self, island: Dict[str, Any], started: float):
        cells = island.pop("cells", [])
        self.stats = _dump(island.pop("stats"))
        # a page can be brought up to date only on the same layout: the base is everything except the lots
        base = _dump(island)
        self.base = hashlib.blake2b(f"{base}|{len(cells)}".encode(), digest_size=8).hexdigest()
        self.cells = {f"{c['x']},{c['y']}": _dump(c) for c in cells}
        text = ",".join(self.cells.values())
        self.version = hashlib.blake2b(f"{self.base}|{text}".encode(), digest_size=8).hexdigest()
        head = base[:-1] + "," if base != "{}" else "{"
        self.body = f'{head}"cells":[{text}],"stats":{self.stats},"snapshot":"{self.version}"}}'.encode()
        self.packed = gzip.compress(self.body, 5, mtime=0)
        self.started = started
        self.asked: Dict[str, Optional[bytes]] = {}             # version of a page -> its answer: many pages ask the same


class MapSnapshot:
    """The newest map of this process and the few versions before it."""

    def __init__(self, db):
        self._db = db
        self._now: Optional[Snapshot] = None
        self._past: "OrderedDict[str, tuple]" = OrderedDict()       # version -> (base, {lot: its JSON})
        self._build: Optional[asyncio.Task] = None
        self.builds = 0
        bus.subscribe("map.version", self._told)

    async def _make(self) -> Snapshot:
        wait = (self._now.started + GAP_S - time.monotonic()) if self._now else 0
        if wait > 0:
            await asyncio.sleep(wait)
        started = time.monotonic()
        island = await read_map(self._db)
        snap = await asyncio.to_thread(Snapshot, island, started)
        self.builds += 1
        before, self._now = self._now, snap
        self._remember(snap.version, snap.base, snap.cells)
        if before and before.version != snap.version and before.base == snap.base:
            changed = _changed(before.cells, snap.cells)
            if len(changed) <= MAX_DELTA:
                bus.publish("map.version", [before.version, snap.version, changed])
        return snap

    def _remember(self, version: str, base: str, cells: Dict[str, str]) -> None:
        self._past[version] = (base, cells)
        self._past.move_to_end(version)
        while len(self._past) > KEEP_VERSIONS:
            self._past.popitem(last=False)

    def _told(self, item) -> None:
        """A new version of another process, as its changes to the one before."""
        before, version, changed = item
        if before in self._past and version not in self._past:
            base, cells = self._past[before]
            self._remember(version, base, {**cells, **changed})

    def _start(self) -> asyncio.Task:
        task = self._build
        if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
            task = self._build = asyncio.create_task(self._make())
            task.add_done_callback(lambda t: t.cancelled() or t.exception())       # the waiting requests report it
        return task

    async def get(self, fresh: bool = False) -> Snapshot:
        asked = time.monotonic()
        snap = self._now
        if fresh:
            while True:
                snap = await asyncio.shield(self._start())
                if snap.started >= asked:
                    return snap
        age = asked - snap.started if snap else math.inf
        if age < FRESH_S:
            return snap
        task = self._start()
        return snap if age < STALE_S else await asyncio.shield(task)

    def changes(self, snap: Snapshot, since: str) -> Optional[bytes]:
        """What a page with the version `since` has to change; None — it needs the whole map."""
        if since == snap.version:
            return f'{{"snapshot":"{snap.version}","since":"{since}","cells":[]}}'.encode()
        if since not in self._past:
            return None
        if since not in snap.asked:
            snap.asked[since] = self._difference(snap, *self._past[since], since)
        return snap.asked[since]

    @staticmethod
    def _difference(snap: Snapshot, base: str, old: Dict[str, str], since: str) -> Optional[bytes]:
        if base != snap.base:
            return None
        changed = _changed(old, snap.cells).values()
        if len(changed) > MAX_DELTA:
            return None
        return (f'{{"snapshot":"{snap.version}","since":"{since}","cells":[{",".join(changed)}],'
                f'"stats":{snap.stats}}}').encode()
