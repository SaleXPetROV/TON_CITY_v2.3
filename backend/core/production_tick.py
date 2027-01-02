"""One logical UTC minute, restartable after any committed owner batch.

The lease is a fencing token, not just an advisory scheduler lock. Transactions
that open, queue or close a period touch the lock, so a stale writer conflicts
with its successor. Owner batches only READ it (`guard`): several run at the same
time, and one shared document would make them wait for each other. They stay safe
because a batch marks its owners and businesses with the period in the same
transaction: of two writers of one owner exactly one commits, the other re-reads
and finds the owner done.

Owners tied by a raw-material contract (one's output goes to the other's stock)
always go together and in order; all the others do not depend on each other, so
the result of a parallel minute is the result of a sequential one.
"""
from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import logging
import math
import secrets
from time import monotonic

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

import blackout
import deliveries
from core import production as p, production_batch as batch, wallet
from core.dtutils import to_aware
from game_systems import EventsSystem

logger = logging.getLogger(__name__)
LEASE = timedelta(seconds=45)
HEARTBEAT_S = 10
LANES = 6                       # owner batches at the same time
LOCK = "economic_tick"


class LostLease(Exception):
    pass


def utcnow():
    return datetime.now(timezone.utc)


async def _configuration(db):
    from core import recipe_versions
    districts = await blackout.district_multipliers(db)
    auto = bool((await deliveries.get_settings(db)).get("auto_shift"))
    await recipe_versions.sync(db)
    return p.configuration(districts, auto)


async def acquire(db, token):
    current = utcnow()
    try:
        return await db.production_locks.find_one_and_update(
            {"_id": LOCK, "$or": [{"token": None}, {"expires_at": {"$lte": current}}]},
            {"$set": {"token": token, "expires_at": current + LEASE, "heartbeat_at": current}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError:
        return None


async def fence(db, token, session, **updates):
    current = utcnow()
    result = await db.production_locks.update_one(
        {"_id": LOCK, "token": token, "expires_at": {"$gt": current}},
        {"$set": {"heartbeat_at": current, "expires_at": current + LEASE, **updates}, "$inc": {"revision": 1}},
        session=session,
    )
    if result.matched_count != 1:
        raise LostLease("production_lease_lost")


async def guard(db, token, session):
    """The same check without writing: for the many transactions of a period that run side by side."""
    if not await db.production_locks.find_one(
            {"_id": LOCK, "token": token, "expires_at": {"$gt": utcnow()}}, {"_id": 1}, session=session):
        raise LostLease("production_lease_lost")


async def _heartbeat(db, token):
    """Keeps the lease while the period runs. If it is lost, `guard` stops the batches."""
    while True:
        await asyncio.sleep(HEARTBEAT_S)
        try:
            await fence(db, token, None)
        except LostLease:
            return
        except Exception:
            logger.warning("production lease heartbeat failed", exc_info=True)


async def _start(db, period, now, token):
    saved = await db.production_runs.find_one({"_id": period})
    if saved:
        if saved["status"] == "completed":
            return saved, None
        cfg = await db.production_configs.find_one({"_id": saved["config_version"]})
        if not cfg or cfg["schema"] != p.SCHEMA:
            raise ValueError("production_config_unavailable")
        return saved, cfg
    cfg = await _configuration(db)
    run = {"_id": period, "period_id": period, "status": "running", "as_of": now.isoformat(),
           "started_at": utcnow().isoformat(), "seed": secrets.token_hex(32),
           "config_version": cfg["version"], "caps_applied": cfg["enforce_caps"],
           "owners_processed": 0, "businesses_processed": 0, "errors": 0, "backlog": 0}

    async def open_run(session):
        await db.production_configs.update_one(
            {"_id": cfg["version"]}, {"$setOnInsert": cfg}, upsert=True, session=session)
        await db.production_runs.insert_one(dict(run), session=session)
        await fence(db, token, session, pending=period)
    await wallet.transact(db, open_run)
    return run, cfg


async def _owner_batch(db, keys, run, cfg, token, scanned):
    async def commit(session):
        stats, events = await batch.process_batch(db, keys, run, cfg, session)
        stats["candidate_rows_read"] += scanned
        stats["batches"] += 1
        # its own record, not a counter in the run: parallel batches would all wait for that one document
        await db.production_batches.insert_one(
            {"period_id": run["_id"], "stats": list(stats.items()), "at": utcnow()}, session=session)
        await guard(db, token, session)
        return events

    events = await wallet.transact(db, commit)
    # No externally visible side effect from an aborted retry.
    if events:
        import quests
        import smart_notify
        if smart_notify._DB is None:
            smart_notify.init(db)
        if quests._DB is None:
            quests.init(db)
        for u, kind, values, ref in events:
            try:
                if kind == batch.SHIFT_STARTED:       # an auto-started shift counts like the button
                    quests.fire(u.get("id"), "shift_start", 1, unique=ref)
                else:
                    smart_notify.send_bg(u, kind, values, ref=ref)
            except Exception:
                logger.warning("Smart notification dispatch failed", exc_info=True)


async def _enqueue(db, run, token, key, exc):
    """Retry one owner separately. Keep raw legacy owner aliases out of logs."""
    ref = wallet.key("production-retry", run["_id"], key)

    async def enqueue(session):
        inserted = await db.production_retries.update_one(
            {"_id": ref}, {"$setOnInsert": {"period_id": run["_id"], "status": "pending", "attempts": 0},
                           "$set": {"error": type(exc).__name__}}, upsert=True, session=session)
        if inserted.upserted_id:
            await db.production_runs.update_one(
                {"_id": run["_id"]}, {"$inc": {"errors": 1, "backlog": 1}}, session=session)
        await fence(db, token, session)
    await wallet.transact(db, enqueue)


async def _process(db, keys, run, cfg, token, scanned):
    try:
        await _owner_batch(db, keys, run, cfg, token, scanned)
    except LostLease:
        raise
    except (ValueError, ArithmeticError, TypeError, batch.SnapshotConflict) as exc:
        # Isolate bad legacy documents without losing progress on healthy owners.
        if len(keys) > 1:
            half = len(keys) // 2
            await _process(db, keys[:half], run, cfg, token, half)
            await _process(db, keys[half:], run, cfg, token, scanned - half)
        elif keys:
            logger.warning("Production owner queued, period=%s error=%s", run["_id"], type(exc).__name__)
            await _enqueue(db, run, token, keys[0], exc)
        else:
            raise


async def _ties(db):
    """{owner: the group he belongs to} for owners tied by raw-material contracts; everybody else is on his own."""
    people = defaultdict(set)
    vassals = {}
    async for c in db.contracts.find({"status": "active", "type": "raw_material"},
                                     {"_id": 0, "vassal_business_id": 1, "patron_id": 1}):
        if c.get("patron_id") and c.get("vassal_business_id"):
            vassals[c["vassal_business_id"]] = c["patron_id"]
    if not vassals:
        return {}
    async for b in db.businesses.find({"id": {"$in": list(vassals)}}, {"_id": 0, "id": 1, "owner": 1}):
        if b.get("owner"):
            people[b["owner"]].add(vassals[b["id"]])
            people[vassals[b["id"]]].add(b["owner"])
    # the same player may stand as an id here and as a wallet there
    async for u in db.users.find(batch.identity_query(list(people)), {k: 1 for k in batch.IDENTITY_FIELDS}):
        first, *rest = batch.aliases(u)
        for other in rest:
            people[first].add(other)
            people[other].add(first)
    group = {}
    for start in people:
        if start in group:
            continue
        queue = [start]
        while queue:
            one = queue.pop()
            if one not in group:
                group[one] = start
                queue.extend(people[one])
    return group


async def _work(db):
    """The period's work as independent lanes; a lane is a list of (owners, scanned) batches done in order."""
    group = await _ties(db)
    tied = defaultdict(list)
    async for keys, scanned in batch.owner_batches(db):
        for key in keys:
            if key in group:
                tied[group[key]].append(key)
        yield [([key for key in keys if key not in group], scanned)]
    small = []
    for owners in tied.values():
        if len(owners) > batch.BATCH:
            yield [(owners[i:i + batch.BATCH], 0) for i in range(0, len(owners), batch.BATCH)]
            continue
        if len(small) + len(owners) > batch.BATCH:
            yield [(small, 0)]
            small = []
        small = small + owners
    if small:
        yield [(small, 0)]


async def side_by_side(lanes, run_lane, limit=LANES):
    """Run `run_lane(lane)` for every lane of an async iterator, at most `limit` at a time. The first error stops all."""
    running = set()

    async def settle(pending):
        done, rest = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
        return rest
    try:
        async for lane in lanes:
            while len(running) >= limit:
                running = await settle(running)
            running.add(asyncio.create_task(run_lane(lane)))
        while running:
            running = await settle(running)
    finally:
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)


async def _retry(db, run, cfg, token):
    """Find queued owners again through the index, avoiding stored PII."""
    period = run["_id"]
    pending = {"period_id": period, "status": "pending"}
    if not await db.production_retries.find_one(pending, {"_id": 1}):
        return
    async for keys, _ in batch.owner_batches(db):
        by_id = {wallet.key("production-retry", period, owner): owner for owner in keys}
        async for record in db.production_retries.find({**pending, "_id": {"$in": list(by_id)}}):
            state = "resolved"
            try:
                await _owner_batch(db, [by_id[record["_id"]]], run, cfg, token, 1)
            except (ValueError, ArithmeticError, TypeError, batch.SnapshotConflict):
                state = "needs_review"

            async def close(session):
                result = await db.production_retries.update_one(
                    {"_id": record["_id"], "status": "pending"},
                    {"$set": {"status": state}, "$inc": {"attempts": 1}}, session=session)
                if state == "resolved" and result.matched_count:
                    await db.production_runs.update_one(
                        {"_id": period}, {"$inc": {"backlog": -1}}, session=session)
                await fence(db, token, session)
            await wallet.transact(db, close)


def _units(totals):
    return {key: value / p.MICRO for key, value in totals.items()}


async def _complete(db, run, cfg, token):
    async def finish(session):
        parts = defaultdict(list)
        async for row in db.production_batches.find({"period_id": run["_id"]}, session=session):
            for name, value in row["stats"]:
                parts[name].append(value)
        totals = {name: sum(v) if all(isinstance(x, int) for x in v) else math.fsum(v) for name, v in parts.items()}
        saved = await db.production_runs.find_one_and_update(
            {"_id": run["_id"], "status": "running"}, {"$inc": {"batches": 0, **totals}},
            return_document=ReturnDocument.AFTER, session=session)
        if not saved:
            raise LostLease("production_period_closed")
        await db.production_batches.delete_many({"period_id": run["_id"]}, session=session)
        elapsed = (utcnow() - to_aware(saved["started_at"])).total_seconds()
        summary = {
            "status": "completed", "completed_at": utcnow().isoformat(), "duration_ms": round(elapsed * 1000),
            "total_production": _units(saved.get("outputs", {})),
            "total_consumption": _units(saved.get("inputs", {})),
        }
        await db.market_prices.update_one(
            {"type": "current"}, {"$setOnInsert": {"prices": cfg["prices"], "updated_at": run["as_of"]}},
            upsert=True, session=session)
        # These are legacy reference statistics, never an actual player payout.
        await db.admin_stats.update_one(
            {"type": "treasury"}, {"$inc": {"total_tax": saved.get("tax", 0),
                                            "total_maintenance": saved.get("maintenance", 0)}},
            upsert=True, session=session)
        snapshot = {
            "_id": "production:" + str(run["_id"]), "type": "tick_snapshot",
            "timestamp": run["as_of"], "period_id": run["_id"], "config_version": cfg["version"],
            "businesses_processed": saved["businesses_processed"], "owners_processed": saved["owners_processed"],
            "total_tax_collected": round(saved.get("tax", 0), 4),
            "total_maintenance_collected": round(saved.get("maintenance", 0), 4),
            # Historic NPC sampling read every user's balance every minute
            # and changed no stock. No synthetic purchases are booked.
            "npc_consumed": {}, "npc_interventions": 0, "inflation_factor": 1.0,
            "bankruptcies": saved.get("bankruptcies", 0), "events": [e.get("id") for e in EventsSystem.roll_events()],
            "market_prices": cfg["prices"], "errors": saved["errors"], "backlog": saved["backlog"], **summary,
        }
        await db.economic_snapshots.insert_one(snapshot, session=session)
        await db.production_runs.update_one(
            {"_id": run["_id"]}, {"$set": summary, "$unset": {"seed": ""}}, session=session)
        await fence(db, token, session, pending=None, last_completed=run["_id"])
        return {k: v for k, v in snapshot.items() if k not in ("_id", "market_prices")}
    return await wallet.transact(db, finish)


async def run_tick(db, *, now=None):
    now = to_aware(now) if now else utcnow()
    period = int(now.timestamp()) // 60
    token = secrets.token_hex(16)
    lock = await acquire(db, token)
    if not lock:
        return {"status": "busy", "period_id": period}
    beat = asyncio.create_task(_heartbeat(db, token))
    try:
        if (lock.get("last_completed") or -1) >= period:
            return {"status": "already_completed", "period_id": period}
        pending = lock.get("pending")
        if pending and pending > period:
            return {"status": "stale_period", "period_id": period}
        periods = [pending, period] if pending and pending != period else [period]
        for target in periods:
            run, cfg = await _start(db, target, now, token)
            if cfg is None:
                continue

            async def lane(batches):
                for keys, scanned in batches:
                    await _process(db, keys, run, cfg, token, scanned)
            await side_by_side(_work(db), lane)
            await _retry(db, run, cfg, token)
            from core.production_supply import supply_tick
            await supply_tick(db, run, cfg, token)
            result = await _complete(db, run, cfg, token)
            logger.info("Production period=%s owners=%s businesses=%s duration_ms=%s backlog=%s",
                        target, result["owners_processed"], result["businesses_processed"],
                        result["duration_ms"], result["backlog"])
            if target == period:
                return result
        return {"status": "already_completed", "period_id": period}
    finally:
        beat.cancel()
        await db.production_locks.update_one(
            {"_id": LOCK, "token": token}, {"$set": {"token": None, "expires_at": utcnow()}})


async def preview(db, *, now=None):
    """Read-only migration dry run. No lock, marker, alert or delivery."""
    now = to_aware(now) if now else utcnow()
    start = monotonic()
    cfg = await _configuration(db)
    run = {"as_of": now.isoformat(), "_id": int(now.timestamp()) // 60, "seed": "dry-run"}
    stats = Counter()
    seen = set()
    async for keys, scanned in batch.owner_batches(db):
        stats["candidate_rows_read"] += scanned
        # The dry run must not write deduplication markers. Keep only the
        # aliases of the current nonempty owners, not their profiles.
        unique = []
        fields = {k: 1 for k in batch.IDENTITY_FIELDS}
        async for doc in db.users.find(batch.identity_query(keys), fields):
            if doc["_id"] not in seen and doc.get("id"):
                unique.append(doc["id"])
                seen.add(doc["_id"])
        if unique:
            changes, _ = await batch.process_batch(db, unique, run, cfg, None, preview=True)
            stats.update(changes)
    return {"period_id": run["_id"], "config_version": cfg["version"], "dry_run": True,
            "duration_ms": round((monotonic() - start) * 1000), "stats": dict(stats)}
