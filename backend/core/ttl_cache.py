"""Tiny in-process TTL cache for hot, rarely-changing reads (admin configs).

Every game event used to read several config documents (leagues, City Pass,
City Market, comeback) from MongoDB. They change only when an admin saves them,
so each process keeps them for a few seconds; saving invalidates at once.
The other processes are told through the bus (core/bus.py); without it they see the change within `ttl` seconds.
"""
import asyncio
import time
from typing import Any, Awaitable, Callable, Dict, Tuple

from core import bus

_store: Dict[str, Tuple[float, Any, Any]] = {}
_loading: Dict[tuple, asyncio.Future] = {}


async def cached(key: str, ttl: float, loader: Callable[[], Awaitable[Any]], owner: Any = None) -> Any:
    """`owner` (e.g. the db object) is kept referenced by the entry and checked
    with `is`, so an id(...) reused by a NEW object can never hit a stale entry.

    One loader at a time: requests that find the entry expired together wait for the same read."""
    hit = _store.get(key)
    now = time.monotonic()
    if hit and hit[0] > now and hit[2] is owner:
        return hit[1]
    slot = (key, id(owner), id(asyncio.get_running_loop()))
    running = _loading.get(slot)
    if running is not None:
        return await asyncio.shield(running)
    task = _loading[slot] = asyncio.ensure_future(loader())
    try:
        value = await asyncio.shield(task)
        # an invalidation during the read means the value may already be old: give it out, but don't keep it
        if ttl > 0 and _loading.get(slot) is task:
            _store[key] = (time.monotonic() + ttl, value, owner)
        return value
    finally:
        if _loading.get(slot) is task:
            _loading.pop(slot)


_ready: Dict[str, Tuple[float, float, Any, Any]] = {}
READY_KEEP_S = 600
READY_LIMIT = 300
_void: Dict[str, float] = {}                 # prefix → when it was last told to forget


async def ready(key: str, fresh_s: float, loader: Callable[[], Awaitable[Any]], owner: Any = None) -> Any:
    """For big tables and reports counted over all players: the last result is given out at once and counted again behind
    the scenes when it is older than `fresh_s`. Only the first request waits, and one that comes when nobody has asked for long (the result is
    5 times older than it should be, or 10 minutes old): yesterday's numbers are never shown as today's.

    Something that takes 2 seconds to count is counted at most every 40, however often it is asked for."""
    async def count():
        began = time.monotonic()
        value = await loader()
        return began, time.monotonic() - began, value

    async def refresh():
        began, took, value = await cached("ready:" + key, 0, count, owner)
        if any(at >= began and key.startswith(p) for p, at in _void.items()):
            # told to forget meanwhile: the value may already be old
            return value
        _ready.pop(key, None)
        _ready[key] = (began, took, value, owner)
        while len(_ready) > READY_LIMIT:
            _ready.pop(next(iter(_ready)))
        return value

    hit = _ready.get(key)
    if not hit or hit[3] is not owner:
        return await refresh()
    began, took, value, _ = hit
    age, good_for = time.monotonic() - began, max(fresh_s, 20 * took)
    if age > min(READY_KEEP_S, 5 * good_for):
        return await refresh()
    if age > good_for and (
            "ready:" + key, id(owner), id(asyncio.get_running_loop())) not in _loading:
        from core.bg import spawn_bg
        spawn_bg(refresh(), "refresh " + key)
    return value


def invalidate(prefix: str = "") -> None:
    """Forget the entries in this process and, a moment later, in all the others."""
    _forget(prefix)
    bus.publish("cache.forget", prefix)


def _forget(prefix: str) -> None:
    now = time.monotonic()
    for p in [p for p, at in _void.items() if now - at > READY_KEEP_S]:
        del _void[p]
    _void[prefix] = now
    for k in [k for k in _store if k.startswith(prefix)]:
        _store.pop(k, None)
    for k in [k for k in _ready if k.startswith(prefix)]:
        _ready.pop(k, None)
    for k in [k for k in _loading if k[0].removeprefix("ready:").startswith(prefix)]:
        _loading.pop(k, None)


bus.subscribe("cache.forget", _forget)
