"""Read-only preflight by default. Run with legacy writers stopped for --apply.

Duplicate legacy usage rows may be archived explicitly. No financial record,
balance, operation or usage count is reversed by this migration.
"""
from __future__ import annotations

import argparse
import asyncio
import json

from core import wallet

UNIQUE = {
    "wallet_operations": [("operation_id",)],
    "wallet_accounts": [("owner_type", "owner_id", "asset")],
    "wallet_ledger": [("operation_id", "line_no")],
    "wallet_reserves": [("reference_id", "source", "asset")],
    "promo_uses": [("promo_id", "user_id")],
    "promos": [("id",), ("code",)],
}
LOOKUPS = {
    "market_trades": [[("source", 1), ("linked", 1), ("ts", -1)]],
    "wallet_operations": [[("actor", 1), ("created_at", -1)], [("reason", 1), ("reference_id", 1)]],
    "wallet_ledger": [[("account", 1), ("asset", 1), ("created_at", -1)]],
    "wallet_reserves": [[("status", 1), ("updated_at", 1)]],
    "wallet_outbox": [[("status", 1), ("updated_at", 1)]],
    "promo_uses_archive": [[("promo_id", 1), ("user_id", 1)]],
    "promos": [[("closed_at", 1), ("created_at", -1)]],
}


async def duplicate_keys(collection, fields):
    pipe = [{"$group": {"_id": {f: "$" + f for f in fields}, "n": {"$sum": 1}}},
            {"$match": {"n": {"$gt": 1}}}]
    async for row in collection.aggregate(pipe, allowDiskUse=True):
        yield row


async def preflight(db):
    result = {"duplicate_groups": {}, "invalid_keys": {}, "archive_candidates": 0}
    for coll, keys in UNIQUE.items():
        for fields in keys:
            label = coll + "." + "+".join(fields)
            bad = {"$or": [{f: {"$in": [None, ""]}} for f in fields]}
            invalid = await db[coll].count_documents(bad)
            if invalid:
                result["invalid_keys"][label] = invalid
            count = 0
            async for group in duplicate_keys(db[coll], fields):
                count += 1
                if coll == "promo_uses":
                    result["archive_candidates"] += group["n"] - 1
            if count:
                result["duplicate_groups"][label] = count
    return result


async def archive_group(db, identity):
    async def apply(session):
        query = db.promo_uses.find(identity, session=session).sort([("used_at", 1), ("_id", 1)])
        kept = None
        count = 0
        async for row in query:
            if row.get("operation_id") or row.get("claim_id"):
                raise RuntimeError("Modern claims require manual reconciliation")
            if kept is None:
                kept = row["_id"]
                continue
            await db.promo_uses_archive.insert_one(
                {"_id": row["_id"], **identity, "original": row, "canonical_id": kept,
                 "archived_at": wallet.utc(), "reason": "legacy_duplicate", "review": "required"}, session=session)
            removed = await db.promo_uses.delete_one({"_id": row["_id"], **identity}, session=session)
            if removed.deleted_count != 1:
                raise RuntimeError("Concurrent writer during migration")
            count += 1
        return count
    return await wallet.transact(db, apply)


async def migrate(db, *, apply=False, archive_duplicates=False):
    before = await preflight(db)
    report = {"preflight": before, "archived": 0, "applied": False}
    if not apply:
        return report
    if before["invalid_keys"] or set(before["duplicate_groups"]) - {"promo_uses.promo_id+user_id"}:
        raise RuntimeError("Resolve invalid or duplicate keys before applying")
    if before["archive_candidates"]:
        if not archive_duplicates:
            raise RuntimeError("Legacy duplicates require review and --archive-duplicates")
        async for group in duplicate_keys(db.promo_uses, ("promo_id", "user_id")):
            report["archived"] += await archive_group(db, group["_id"])
        after = await preflight(db)
        if after["duplicate_groups"] or after["invalid_keys"]:
            raise RuntimeError("Preflight failed after archive")
    for name, keys in UNIQUE.items():
        for fields in keys:
            await db[name].create_index([(f, 1) for f in fields], unique=True)
    for name, keys in LOOKUPS.items():
        for fields in keys:
            await db[name].create_index(fields)
    report["applied"] = True
    return report


if __name__ == "__main__":
    from core import db
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--archive-duplicates", action="store_true")
    args = parser.parse_args()
    if args.archive_duplicates and not args.apply:
        parser.error("--archive-duplicates requires --apply")
    print(json.dumps(asyncio.run(migrate(db, **vars(args))), indent=2))

