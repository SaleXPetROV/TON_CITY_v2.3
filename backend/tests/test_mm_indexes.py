"""City Market indexes: the start-up must not fail when an older plain index of the same name exists.

core.db_indexes used to create a plain `mm_daily.day_1`; server start-up then asked for a unique one with the
same name and Mongo refused (IndexKeySpecsConflict), so the backend did not start on such a database.

Real Mongo on the local replica set (GRAM_TEST_MONGO).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tz"))
from tzkit import rs  # noqa: E402


def test_unique_city_market_indexes_replace_an_older_plain_index():
    import market_maker as mm

    async def go(db):
        await db.mm_daily.create_index("day")                      # what an older start-up left behind
        await db.mm_inventory.create_index("resource")
        await mm.ensure_unique_indexes(db)
        await mm.ensure_unique_indexes(db)                         # a second start-up changes nothing
        for coll, name in (("mm_daily", "day_1"), ("mm_inventory", "resource_1")):
            info = await db[coll].index_information()
            assert info[name].get("unique") is True, (coll, info[name])
    rs(go)
