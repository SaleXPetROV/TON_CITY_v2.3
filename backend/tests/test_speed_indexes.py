"""Speed, step 1: the frequent actions never read a whole table. MongoDB itself says how it would search."""
import pytest

from core.db_indexes import INDEXES, ensure_all, keys_of
from tests.tz.tzkit import rs

ANY = {"$in": ["a", "b"]}
# what the frequent requests and the background jobs ask: (table, filter, order)
ASKED = [
    ("users", {"$or": [{"id": "a"}, {"email": "a"}, {"wallet_address": "a"}, {"username": "a"}]}, None),
    ("users", {"id": ANY}, None),
    ("users", {"telegram_id": 5}, None),
    ("users", {"$or": [{"telegram_chat_id": "5"}, {"telegram_chat_id_bidx": "5"}]}, None),
    ("users", {}, [("created_at", -1)]),
    ("businesses", {"owner": ANY}, None),
    ("businesses", {"$or": [{"owner": ANY}, {"owner_wallet": ANY}]}, None),
    ("businesses", {"rental_owner": "a"}, None),
    ("businesses", {"island_id": "a", "x": 1, "y": 2}, None),
    ("businesses", {"patron_id": "a"}, None),
    ("plots", {"island_id": "a", "x": 1, "y": 2}, None),
    ("plots", {"owner": ANY}, None),
    ("land_listings", {"status": "active"}, [("created_at", -1)]),
    ("market_listings", {"status": "active", "resource_type": "energy"}, [("created_at", 1)]),
    ("market_listings", {"seller_id": "a", "status": "active"}, None),
    ("transactions", {"user_id": "a"}, [("created_at", -1)]),
    ("transactions", {"tx_type": "withdrawal", "status": "pending"}, None),
    ("transactions", {}, [("created_at", -1)]),
    ("deposits", {"user_id": "a"}, None),
    ("credits", {"borrower_id": "a", "status": "active"}, None),
    ("contracts", {"vassal_business_id": ANY, "status": "active"}, None),
    ("contracts", {"patron_id": "a", "status": "active"}, None),
    ("tenders", {"status": "open"}, [("created_at", -1)]),
    ("notifications", {"user_id": "a"}, [("created_at", -1)]),
    ("notifications", {"user_id": "a", "type": "x", "telegram_sent": True}, None),
    ("user_task_status", {"user_id": "a", "status": "done"}, None),
    ("resource_transactions", {"user_id": "a", "period_id": 1}, None),
    ("production_retries", {"period_id": 1, "status": "pending"}, None),
    ("rentals", {"renter_id": "a", "status": "active"}, None),
]


def _stages(plan):
    if isinstance(plan, dict):
        if "stage" in plan:
            yield plan["stage"]
        for v in plan.values():
            yield from _stages(v)
    elif isinstance(plan, list):
        for v in plan:
            yield from _stages(v)


def test_no_frequent_action_reads_a_whole_table():
    async def go(db):
        for name in {name for name, *_ in ASKED}:
            await db[name].insert_one({"id": "a"})
        made = await ensure_all(db)
        assert made["skipped"] == 0
        assert (await ensure_all(db))["ok"] == 0                     # the next start creates nothing again
        slow = []
        for name, flt, order in ASKED:
            cursor = db[name].find(flt)
            if order:
                cursor = cursor.sort(order)
            stages = set(_stages((await cursor.explain())["queryPlanner"]["winningPlan"]))
            if stages & {"COLLSCAN", "SORT"}:
                slow.append((name, flt, order, stages))
        assert not slow
    rs(go)


def test_the_list_of_indexes_is_written_correctly():
    for name, specs in INDEXES.items():
        assert len(specs) == len(set(specs)), name
        for spec in specs:
            assert all(field and order in (1, -1) for field, order in keys_of(spec)), (name, spec)
