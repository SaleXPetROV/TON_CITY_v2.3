"""The per-player business limit (3) counts businesses and lots on the CURRENT city map only.

A player with 2 businesses was told «max_plots_reached» when buying a third: the count took every plot record with
his name, and the move to the new city map had kept his old-map plots as archived records
(island_id «ton_island_legacy») — they were counted as lots.
"""
import asyncio
import os
import sys

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))

import rental  # noqa: E402


def test_old_map_plots_and_the_tutorial_do_not_take_a_place():
    async def go():
        db = mongomock_motor.AsyncMongoMockClient()["limit"]
        await db.businesses.insert_many([{"id": f"b{i}", "owner": "u"} for i in range(2)]
                                        + [{"id": "tut", "owner": "u", "tutorial": True}])
        await db.plots.insert_many([{"id": f"p{i}", "island_id": "ton_island", "owner": "u"} for i in range(2)]
                                   + [{"id": f"old{i}", "island_id": "ton_island_legacy", "archived": True, "owner": "u"}
                                      for i in range(3)])
        assert await rental.count_user_lots(db, ["u", None]) == 2             # 2 of 3: a third can be bought
        await db.plots.insert_one({"id": "empty", "island_id": "ton_island", "owner": "u"})   # a bought empty lot
        assert await rental.count_user_lots(db, ["u"]) == 3
        await db.businesses.insert_one({"id": "rented-out", "owner": "renter", "rental_owner": "v"})
        assert await rental.count_user_lots(db, ["v"]) == 1                   # rented out still counts
        assert await rental.count_user_lots(db, [None]) == 0
    asyncio.run(go())
