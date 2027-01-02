"""Who is in the game now: `online_presence` — one row per player, written in batches.

Every open app says «I am here» twice a minute and keeps a socket open. Each process collects these marks and writes
them together every few seconds, so thousands of players cost a few database calls, and every process sees everybody.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from pymongo import UpdateOne

logger = logging.getLogger(__name__)

FLUSH_S = 10
ONLINE_MINUTES = 5
also = []                                   # plain functions called with every write (support presence)
_marks: Dict[str, Dict[str, Any]] = {}
_task: Optional[asyncio.Task] = None


async def touch(db, user_id: str, source: Optional[str] = None, **fields) -> None:
    """The player is here now. `source` (web / telegram) is known from the app's heartbeat, not from a socket."""
    if not user_id:
        return
    mark = _marks.setdefault(str(user_id), {})
    mark.update(fields, last_seen=datetime.now(timezone.utc).isoformat())
    if source:
        mark["source"] = source
    if _task is None:                       # no writer in this process (tests, scripts)
        await flush(db)


async def flush(db) -> int:
    global _marks
    marks, _marks = _marks, {}
    if marks:
        await db.online_presence.bulk_write([
            UpdateOne({"user_id": uid}, {"$set": {"user_id": uid, **m},
                                         **({} if "source" in m else {"$setOnInsert": {"source": "web"}})}, upsert=True)
            for uid, m in marks.items()], ordered=False)
    return len(marks)


async def online_count(db) -> int:
    since = (datetime.now(timezone.utc) - timedelta(minutes=ONLINE_MINUTES)).isoformat()
    return await db.online_presence.count_documents({"last_seen": {"$gte": since}})


async def _loop(db) -> None:
    while True:
        await asyncio.sleep(FLUSH_S)
        try:
            for tell in also:
                tell()
            await flush(db)
        except Exception as e:
            logger.warning("presence: %s", e)


def start(db) -> None:
    global _task
    if _task is None:
        _task = asyncio.create_task(_loop(db))


async def stop(db) -> None:
    global _task
    if _task is not None:
        _task.cancel()
        _task = None
        try:
            await flush(db)
        except Exception as e:
            logger.warning("presence: %s", e)
