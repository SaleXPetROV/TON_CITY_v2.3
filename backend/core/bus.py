"""Short messages between the processes of the server: live notifications, chat, «this was changed».

A player's socket is open in one process, the event may happen in another (or in the background-jobs process). Whoever
has an event gives it to its own sockets and `publish`es it here; every other process gets it within a few
milliseconds and gives it to its sockets.

Transport: Redis pub/sub when REDIS_URL is set, otherwise a small capped MongoDB collection with a tailable cursor —
nothing extra to install. Messages are live-only: nothing is kept for a process that was not running, so money and
anything else that must not be lost never goes this way.
"""
import asyncio
import json
import logging
import os
import time
import uuid
from collections import deque
from typing import Any, Awaitable, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

INSTANCE = uuid.uuid4().hex[:12]           # this process
COLLECTION, CHANNEL = "bus", "gram:bus"
CAPPED_BYTES = 32 * 1024 * 1024
BATCH = 200
MAX_WAITING = 20_000                       # messages kept while the transport is down; older ones are dropped

_handlers: Dict[str, List[Callable[[Any], Optional[Awaitable]]]] = {}
_out: deque = deque(maxlen=MAX_WAITING)
_wake: Optional[asyncio.Event] = None
_tasks: List[asyncio.Task] = []
_running: set = set()


def redis_url() -> str:
    return os.environ.get("REDIS_URL", "").strip()


def subscribe(topic: str, handler: Callable[[Any], Optional[Awaitable]]) -> None:
    """`handler(data)` (plain or async) gets what the OTHER processes publish to `topic`."""
    _handlers.setdefault(topic, []).append(handler)


def publish(topic: str, data: Any) -> None:
    """Give `data` (plain JSON; dates become text) to all other processes. Never waits and never fails the caller."""
    if not _tasks:                          # the bus is not started (tests, scripts): there is nobody else
        return
    _out.append((topic, data))
    _wake.set()


def running() -> bool:
    return bool(_tasks)


def _encode(batch) -> str:
    return json.dumps([[t, d] for t, d in batch], default=str, ensure_ascii=False, separators=(",", ":"))


async def _deliver(raw: str) -> None:
    for topic, data in json.loads(raw):
        for handler in _handlers.get(topic, ()):
            try:
                result = handler(data)
                if asyncio.iscoroutine(result):        # a slow socket must not hold the messages behind it
                    task = asyncio.create_task(result)
                    _running.add(task)
                    task.add_done_callback(_running.discard)
            except Exception:
                logger.warning("bus handler of %s failed", topic, exc_info=True)


async def _writer(send: Callable[[str], Awaitable]) -> None:
    while True:
        await _wake.wait()
        _wake.clear()
        while _out:
            batch = [_out.popleft() for _ in range(min(BATCH, len(_out)))]
            try:
                await send(_encode(batch))
            except Exception as e:
                logger.warning("bus: %d message(s) not sent: %s", len(batch), e)
                await asyncio.sleep(1)


async def _forever(listen: Callable[[], Awaitable]) -> None:
    while True:
        try:
            await listen()
        except Exception as e:
            logger.warning("bus: reconnecting: %s", e)
        await asyncio.sleep(1)


# ── MongoDB ──
def _mongo(db):
    from pymongo import CursorType
    from pymongo.errors import CollectionInvalid, OperationFailure
    from core import mongo
    store = mongo.client()[db.name]
    seen: deque = deque(maxlen=5000)

    async def prepare():
        try:
            await store.create_collection(COLLECTION, capped=True, size=CAPPED_BYTES)
        except (CollectionInvalid, OperationFailure):
            pass                                        # another process made it
        # a tailable cursor dies at once on an empty collection
        await store[COLLECTION].insert_one({"_id": uuid.uuid4().hex, "src": INSTANCE, "at": time.time(), "m": "[]"})

    async def send(raw):
        await store[COLLECTION].insert_one({"_id": uuid.uuid4().hex, "src": INSTANCE, "at": time.time(), "m": raw})

    since = [time.time()]

    async def listen():
        await prepare()
        # a reconnect looks a little back (clocks, late writes); `seen` keeps messages from coming twice
        cursor = store[COLLECTION].find({"src": {"$ne": INSTANCE}, "at": {"$gt": since[0] - 2}},
                                        cursor_type=CursorType.TAILABLE_AWAIT).max_await_time_ms(5000)
        known = set(seen)
        while cursor.alive:
            async for doc in cursor:
                since[0] = max(since[0], doc["at"])
                if doc["_id"] in known:
                    continue
                seen.append(doc["_id"])
                await _deliver(doc["m"])
    return send, listen


# ── Redis ──
def _redis():
    import redis.asyncio as aioredis
    conn = aioredis.from_url(redis_url(), decode_responses=True, health_check_interval=30)

    async def send(raw):
        await conn.publish(CHANNEL, INSTANCE + raw)

    async def listen():
        async with conn.pubsub() as ps:
            await ps.subscribe(CHANNEL)
            async for msg in ps.listen():
                if msg["type"] == "message" and not msg["data"].startswith(INSTANCE):
                    await _deliver(msg["data"][len(INSTANCE):])
    return send, listen


async def start(db) -> str:
    """Connect this process to the others. Returns the transport."""
    global _wake
    if _tasks:
        return "running"
    kind = "mongo"
    if redis_url():
        try:
            import redis  # noqa: F401
            send, listen = _redis()
            kind = "redis"
        except ImportError:
            logger.warning("REDIS_URL is set, but the redis package is missing (pip install -r requirements.txt)")
    if kind == "mongo":
        send, listen = _mongo(db)
    _wake = asyncio.Event()
    _tasks.extend((asyncio.create_task(_writer(send)), asyncio.create_task(_forever(listen))))
    return kind


async def stop() -> None:
    tasks, _tasks[:] = list(_tasks), []
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
