"""Long work (mailings) goes to the background-jobs process: it does not slow the site and survives its restart.

    long_jobs.register("announcement", run, interrupted)      at import: `await run(db, **args)`
    await long_jobs.start(db, "announcement", id="…")         anywhere: returns at once

A job is a document of `long_jobs`; the process that runs the background jobs takes it within a moment. A job whose
process died is NOT repeated (half of the players would get the mailing twice): it is marked `interrupted`.
"""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Dict, Optional, Tuple

from core import bus
from core.bg import spawn_bg

logger = logging.getLogger(__name__)

COLLECTION = "long_jobs"
LOOK_S, ALIVE_S, DEAD_S = 5, 15, 60
_kinds: Dict[str, Tuple[Callable[..., Awaitable], Optional[Callable[..., Awaitable]]]] = {}
_worker: Optional[asyncio.Task] = None
_wake = asyncio.Event()
_running: Dict[str, asyncio.Task] = {}


def register(kind: str, run, interrupted=None) -> None:
    _kinds[kind] = (run, interrupted)


async def start(db, kind: str, **args) -> None:
    if not bus.running():                   # tests, scripts: nobody else is there
        spawn_bg(_kinds[kind][0](db, **args), kind)
        return
    await db[COLLECTION].insert_one({"_id": uuid.uuid4().hex, "kind": kind, "args": args, "status": "new",
                                     "created_at": datetime.now(timezone.utc)})
    _wake.set()
    bus.publish("long_jobs.new", None)


async def _run(db, job) -> None:
    async def alive():
        while True:
            await asyncio.sleep(ALIVE_S)
            await db[COLLECTION].update_one({"_id": job["_id"]}, {"$set": {"alive_at": datetime.now(timezone.utc)}})
    beat, status, error = asyncio.create_task(alive()), "interrupted", None
    try:
        await _kinds[job["kind"]][0](db, **job["args"])
        status = "done"
    except Exception as e:
        logger.error("%s failed", job["kind"], exc_info=True)
        status, error = "failed", str(e)[:300]
    finally:
        beat.cancel()
        await db[COLLECTION].update_one({"_id": job["_id"]}, {"$set": {
            "status": status, "error": error, "finished_at": datetime.now(timezone.utc)}})
        _running.pop(job["_id"], None)


async def take(db) -> int:
    """Start everything that is waiting; mark what died with its process."""
    now, n = datetime.now(timezone.utc), 0
    while job := await db[COLLECTION].find_one_and_update(
            {"status": "running", "alive_at": {"$lt": now - timedelta(seconds=DEAD_S)}},
            {"$set": {"status": "interrupted", "finished_at": now}}):
        logger.warning("long job %s was interrupted", job["kind"])
        gone = (_kinds.get(job["kind"]) or (None, None))[1]
        if gone:
            await gone(db, **job["args"])
    while job := await db[COLLECTION].find_one_and_update(
            {"status": "new", "kind": {"$in": list(_kinds)}},
            {"$set": {"status": "running", "alive_at": now, "by": bus.INSTANCE}}, sort=[("created_at", 1)]):
        _running[job["_id"]] = asyncio.create_task(_run(db, job))
        n += 1
    return n


async def _work(db) -> None:
    indexed = False
    while True:
        _wake.clear()
        try:
            if not indexed:                            # inside: the database may be away at this very moment
                await db[COLLECTION].create_index([("status", 1), ("created_at", 1)])
                await db[COLLECTION].create_index("finished_at", expireAfterSeconds=30 * 86400)
                indexed = True
            await take(db)
        except Exception as e:
            logger.warning("long jobs: %s", e)
        try:
            await asyncio.wait_for(_wake.wait(), LOOK_S)
        except asyncio.TimeoutError:
            pass


def start_worker(db) -> None:
    global _worker
    if _worker is None:
        _worker = asyncio.create_task(_work(db))


def stop_worker() -> None:
    """Takes nothing new; what is running goes on while the process lives."""
    global _worker
    if _worker is not None:
        _worker.cancel()
        _worker = None


bus.subscribe("long_jobs.new", lambda _: _wake.set())
