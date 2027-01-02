"""The City treasury's totals (admin_stats, type «treasury»): one record that every purchase adds its tax to.

Two transactions may not write one record: with many purchases at once each waited for all the others and was made
again and again (40 purchases — 293 repeats). So a transaction writes its own small record into `treasury_parts`; right
after the commit the parts are added to the totals in one step. A part is committed together with its purchase and is
removed together with being added: nothing is lost and nothing is counted twice, whatever stops in between (`fold`
runs in the background jobs too).
"""
import logging
from datetime import datetime, timezone
from typing import Dict

from pymongo.errors import PyMongoError

from core import atomic

logger = logging.getLogger(__name__)
TOTALS = {"type": "treasury"}
PARTS = "treasury_parts"
MANY = 1000
_folding = {"now": False, "again": False}


async def add(db, amounts: Dict[str, float]) -> None:
    if not atomic.active():
        await db.admin_stats.update_one(TOTALS, {"$inc": amounts}, upsert=True)
        return
    store = atomic.bind(db)
    await store[PARTS].insert_one({"add": dict(amounts), "at": datetime.now(timezone.utc)})
    atomic.later(fold, store.source)


async def fold(db) -> None:
    """Add the waiting parts to the totals. One at a time; whoever comes meanwhile is served by the running one."""
    if _folding["now"]:
        _folding["again"] = True
        return
    _folding["now"] = True
    try:
        while True:
            _folding["again"] = False
            try:
                while await _fold_some(db) == MANY:
                    pass
            except PyMongoError as e:            # another process is at it, or the database is away: the next one will do it
                logger.debug("treasury parts wait: %s", e)
                return
            if not _folding["again"]:
                return
    finally:
        _folding["now"] = False


async def _fold_some(db) -> int:
    async with await db.client.start_session() as session:
        started = session.start_transaction()
        if hasattr(started, "__await__"):
            await started
        try:
            rows = await db[PARTS].find({}, session=session).limit(MANY).to_list(MANY)
            total: Dict[str, float] = {}
            for row in rows:
                for field, value in row["add"].items():
                    total[field] = total.get(field, 0) + value
            if rows:
                gone = await db[PARTS].delete_many({"_id": {"$in": [r["_id"] for r in rows]}}, session=session)
                if gone.deleted_count != len(rows):
                    raise PyMongoError("somebody else added these parts")
                await db.admin_stats.update_one(TOTALS, {"$inc": total}, upsert=True, session=session)
            await session.commit_transaction()
            return len(rows)
        except BaseException:
            if session.in_transaction:
                await session.abort_transaction()
            raise
