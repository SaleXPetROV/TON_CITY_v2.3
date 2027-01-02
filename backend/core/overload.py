"""Too many requests at once: a short orderly queue instead of a collapse.

A process works on at most MAX_ACTIVE requests; the others wait, those that change something first. Whoever has waited
WAIT_S (or finds the queue full) gets 503 «overloaded» BEFORE anything was done: the operation has not started, no
money moved, the player can simply repeat it. A request that was let in always runs to its end.

The same place measures how long the answers take (core/load_watch.py tells the admins).
"""
import asyncio
import json
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from contextvars import ContextVar

from core import load_watch


def _number(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


MAX_ACTIVE = _number("GRAM_MAX_ACTIVE", 32)          # more at once would only make every one of them slower
MAX_WAITING = _number("GRAM_MAX_WAITING", 400)
WAIT_S = 3.0
READS = ("GET", "HEAD", "OPTIONS")
# never in the queue: the health check (a busy server is not a dead one) and the bot (Telegram would stop sending)
FREE = ("/api/health", "/api/telegram/webhook")

BODY = json.dumps({"detail": {"code": "overloaded"}}).encode()


class Gate:
    """`await enter(first)` → True when let in; then `leave()`."""

    def __init__(self, active: int = MAX_ACTIVE, waiting: int = MAX_WAITING, wait_s: float = WAIT_S):
        self.max_active, self.max_waiting, self.wait_s = active, waiting, wait_s
        self.active = 0
        self.first, self.others = deque(), deque()    # futures: writes, reads

    def waiting(self) -> int:
        return len(self.first) + len(self.others)

    async def enter(self, first: bool) -> bool:
        if self.active < self.max_active:
            self.active += 1
            return True
        if self.waiting() >= self.max_waiting:
            return False
        place = asyncio.get_running_loop().create_future()
        line = self.first if first else self.others
        line.append(place)
        timer = asyncio.get_running_loop().call_later(self.wait_s, lambda: place.done() or place.set_result(False))
        try:
            return await place
        except asyncio.CancelledError:                 # the player left; a place given at this very moment goes on
            if place.done() and not place.cancelled() and place.result():
                self.leave()
            raise
        finally:
            timer.cancel()
            if place in line:
                line.remove(place)

    def leave(self) -> None:
        if self.active > self.max_active:              # somebody came back from outside() over the limit
            self.active -= 1
            return
        for line in (self.first, self.others):
            while line:
                place = line.popleft()
                if not place.done():
                    place.set_result(True)             # the place passes on: `active` stays
                    return
        self.active -= 1


_place: ContextVar = ContextVar("overload_place", default=None)     # of the request being answered


@asynccontextmanager
async def outside():
    """Around a slow call to somebody else's server: the request gives its place to others while it only waits."""
    place = _place.get()
    if place is None or not place["held"]:             # a background task, or the answer has already been given
        yield
        return
    place["out"] += 1
    if place["out"] == 1:
        place["gate"].leave()
    try:
        yield
    finally:
        place["out"] -= 1
        if place["out"] == 0:
            place["gate"].active += 1


class OverloadMiddleware:
    """The outermost layer (plain ASGI)."""

    def __init__(self, app, gate: Gate = None):
        self.app, self.gate = app, gate or Gate()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(FREE):
            return await self.app(scope, receive, send)
        began = time.perf_counter()
        if not await self.gate.enter(scope["method"] not in READS):
            load_watch.refused()
            await send({"type": "http.response.start", "status": 503, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(BODY)).encode()),
                (b"retry-after", b"3"), (b"cache-control", b"no-store")]})
            return await send({"type": "http.response.body", "body": BODY})
        place = {"gate": self.gate, "held": True, "out": 0}
        token = _place.set(place)
        try:
            await self.app(scope, receive, send)
        finally:
            _place.reset(token)
            place["held"] = False
            self.gate.leave()
            load_watch.answered(scope["method"], scope["path"], time.perf_counter() - began)
