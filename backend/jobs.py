"""The background jobs of the game in a process of their own: production, payments, mailings, reminders, repairs.

    python jobs.py            run them (only one process at a time does the work: scheduler_leader.py)

Nothing has to be configured. A process of the site that sees nobody running the jobs starts this one itself and
watches it (`supervise`). For full independence from restarts of the site run it as a service
(deploy/gram-jobs.service, `jobs` in docker-compose.yml): then the site only watches.
"""
import asyncio
import logging
import os
import re
import signal
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("jobs")

LOOK_EVERY_S = 5
LEASE_S = 30                 # which process of the site watches the jobs process
SPARE_AFTER_S = 60           # a started-by-the-site process leaves when another one has been doing the jobs this long
_supervisor = None


# ── the process itself ──
async def _serve(child_of: int) -> None:
    from server import app
    import scheduler_leader
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with app.router.lifespan_context(app):
        logger.info("⚙️ background jobs process is ready (pid %s)", os.getpid())
        idle_since = time.monotonic()
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), 2)
            except asyncio.TimeoutError:
                pass
            if scheduler_leader.is_leader():
                idle_since = time.monotonic()
            if child_of and os.getppid() != child_of:
                logger.info("the site process is gone: leaving")
                break
            if child_of and time.monotonic() - idle_since > SPARE_AFTER_S:
                logger.info("another process runs the jobs: leaving")
                break


def main() -> None:
    os.environ["GRAM_ROLE"] = "jobs"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    child_of = os.getppid() if "--child" in sys.argv else 0
    try:
        import uvloop
        uvloop.run(_serve(child_of))
    except ImportError:
        asyncio.run(_serve(child_of))


# ── the site's side ──
async def _somebody_works(db) -> bool:
    lock = await db.scheduler_locks.find_one({"_id": "scheduler_leader"}, {"expires_at": 1})
    until = (lock or {}).get("expires_at")
    return bool(until) and until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)


async def _my_turn(db) -> bool:
    """Only one process of the site starts the jobs process."""
    from pymongo.errors import DuplicateKeyError
    now, me = datetime.now(timezone.utc), f"{os.getpid()}"
    try:
        await db.scheduler_locks.update_one(
            {"_id": "jobs_supervisor", "$or": [{"owner": me}, {"expires_at": {"$lt": now}}]},
            {"$set": {"owner": me, "expires_at": now + timedelta(seconds=LEASE_S)}}, upsert=True)
        return True
    except DuplicateKeyError:
        return False


async def _supervise(db) -> None:
    child, failures, started = None, 0, 0.0
    try:
        while True:
            try:
                if child and child.returncode is not None:
                    quick = time.monotonic() - started < 60
                    failures = failures + 1 if child.returncode and quick else 0
                    (logger.error if child.returncode else logger.info)("jobs process ended with code %s", child.returncode)
                    await db.scheduler_locks.delete_one({"_id": "scheduler_leader", "owner": {
                        "$regex": "^" + re.escape(f"{socket.gethostname()}:{child.pid}:")}})     # killed: it holds nothing any more
                    child = None
                    await asyncio.sleep(min(60, 2 ** failures) if failures else 0)
                if child:
                    await _my_turn(db)                                   # keep the lease while it lives
                elif not await _somebody_works(db) and await _my_turn(db):
                    started = time.monotonic()
                    child = await asyncio.create_subprocess_exec(
                        sys.executable, str(Path(__file__).resolve()), "--child", env={**os.environ, "GRAM_ROLE": "jobs"})
                    logger.info("⚙️ background jobs started in their own process (pid %s)", child.pid)
            except Exception as e:
                logger.error("jobs process: %s", e)
            await asyncio.sleep(LOOK_EVERY_S)
    finally:
        if child and child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 15)
            except asyncio.TimeoutError:
                child.kill()
        await db.scheduler_locks.delete_one({"_id": "jobs_supervisor", "owner": str(os.getpid())})


def supervise(db) -> None:
    global _supervisor
    if _supervisor is None:
        _supervisor = asyncio.create_task(_supervise(db))


async def stop_supervising() -> None:
    global _supervisor
    if _supervisor:
        task, _supervisor = _supervisor, None
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    main()
