"""H14: the city opens a new block of districts at 80% owned lots; block copies keep the type mix."""
import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone

from mongomock_motor import AsyncMongoMockClient

import city_expansion as ce
from city_island import build_city_island


def _types(cells):
    return Counter(c["pre_business"] for c in cells)


def test_block_is_a_full_copy_with_the_same_types_and_new_ids():
    base = build_city_island()
    block = ce.block_cells(1)
    assert len(block["cells"]) == len(base["cells"]) == 478
    assert _types(block["cells"]) == _types(base["cells"])
    base_xy = {(c["x"], c["y"]) for c in base["cells"]}
    assert not base_xy & {(c["x"], c["y"]) for c in block["cells"]}
    assert min(c["slot_id"] for c in block["cells"]) == 479
    assert {c["district"] for c in block["cells"]} == {5, 6, 7, 8}
    assert all(c["owner"] is None and c["is_available"] for c in block["cells"])


def test_plan_capacity_grows_with_applicants_and_respects_the_cap():
    assert ce.plan_capacity(300)["blocks"] == 0           # 300 of 478 is below 80%
    assert ce.plan_capacity(400)["blocks"] == 1           # 400 / 478 = 83.7%
    ten, fifty = ce.plan_capacity(10_000), ce.plan_capacity(50_000)
    assert ten["served"] == 10_000 and fifty["served"] > ten["served"]
    assert ce.plan_capacity(10 ** 6)["blocks"] == ce.DEFAULTS["max_blocks"]
    assert ce.plan_capacity(10_000, max_blocks=0)["served"] == 478


def test_settings_ignore_bad_values():
    cfg = ce.settings({"threshold_pct": "abc", "max_blocks": -1, "cooldown_hours": 5, "enabled": 0})
    assert cfg["threshold_pct"] == 80 and cfg["max_blocks"] == 100 and cfg["cooldown_hours"] == 5
    assert cfg["enabled"] is False


async def _seed(db, owned):
    island = build_city_island()
    await db.islands.insert_one(island)
    await db.admin_settings.insert_one({"type": "city_expansion", "enabled": True})
    await db.plots.insert_many([{"island_id": "ton_island", "x": c["x"], "y": c["y"], "owner": f"u{i}"}
                                for i, c in enumerate(island["cells"][:owned])])


def test_ensure_capacity_opens_one_block_once_and_honours_cooldown():
    async def run():
        db = AsyncMongoMockClient().c2_expansion
        await _seed(db, 383)                               # 383 / 478 = 80.1%
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        results = await asyncio.gather(*(ce.ensure_capacity(db, now) for _ in range(10)))
        assert sum(1 for r in results if r) == 1
        island = await db.islands.find_one({"id": "ton_island"})
        assert island["expansion_blocks"] == 1 and island["total_cells"] == 956 == len(island["cells"])
        assert len(island["districts"]) == 8
        # the new block is nearly empty: no further block, whatever the clock says
        assert await ce.ensure_capacity(db, now + timedelta(days=3)) is None
        # fill the second block too: the cooldown still holds within 24 hours
        await db.plots.insert_many([{"island_id": "ton_island", "x": c["x"], "y": c["y"], "owner": f"v{i}"}
                                    for i, c in enumerate(island["cells"][478:478 + 400])])
        assert await ce.ensure_capacity(db, now + timedelta(hours=2)) is None
        assert (await ce.ensure_capacity(db, now + timedelta(hours=25)))["block"] == 2
        state = await ce.status(db)
        assert state["blocks"] == 2 and state["total_cells"] == 478 * 3
    asyncio.run(run())


def test_below_threshold_or_disabled_nothing_opens():
    async def run():
        db = AsyncMongoMockClient().c2_expansion_off
        await _seed(db, 300)
        assert await ce.ensure_capacity(db) is None
        await db.plots.insert_many([{"island_id": "ton_island", "x": 1000 + i, "y": 0, "owner": f"w{i}"}
                                    for i in range(100)])
        await db.admin_settings.delete_one({"type": "city_expansion"})       # off by default: the map is finite
        assert await ce.ensure_capacity(db) is None
        state = await ce.status(db)
        assert state["blocks"] == 0 and state["lots_until_next"] == 0
    asyncio.run(run())
