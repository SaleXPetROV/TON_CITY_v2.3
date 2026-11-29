"""Склад → «Усилители» shows ONLY the gift tier-3 units (`<res>_tutorial` — tutorial, quests, City Pass): they can't be
sold. The player's own tier-3 stock is a sellable resource — it stays on the warehouse and is switched on from its card.
Activating `<res>_tutorial` spends a gift unit only, never the sellable stock.

    cd backend && python -m pytest tests/test_booster_gift_only.py -q
"""
import asyncio
from types import SimpleNamespace

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
from fastapi import HTTPException  # noqa: E402

import boosters as bo  # noqa: E402
from routes import buffs  # noqa: E402

U = SimpleNamespace(id="u", wallet_address=None, email="u@x", username="u")


def run(c):
    return asyncio.run(c)


async def world():
    db = mongomock_motor.AsyncMongoMockClient()["boost_gift"]
    await db.users.insert_one({"id": "u", "email": "u@x", "username": "u", "businesses_owned": ["b1"],
                               "resources": {"gold_bill": 5, "neuro_core": 2, "neuro_core_tutorial": 1}})
    await db.businesses.insert_one({"id": "b1", "owner": "u", "business_type": "helios", "status": "active"})
    r = buffs.create_buffs_router(db)
    act = {route.path: route.endpoint for route in r.routes}["/api/resource-buffs/activate/{resource_id}"]
    return db, act


def test_the_boosters_tab_lists_only_gift_units():
    async def go():
        db, _ = await world()
        inv = await bo.inventory(db, "u")
        assert [(x["key"], x["resource"], x["count"]) for x in inv["t3_items"]] == [("neuro_core_tutorial", "neuro_core", 1)]
    run(go())


def test_a_gift_activation_never_spends_the_sellable_stock(monkeypatch):
    async def go():
        db, act = await world()
        import core.helpers as h

        async def has_biz(db_, user):
            return True
        monkeypatch.setattr(h, "user_has_active_business", has_biz)
        await act("neuro_core_tutorial", current_user=U)
        u = await db.users.find_one({"id": "u"})
        assert u["resources"]["neuro_core_tutorial"] == 0 and u["resources"]["neuro_core"] == 2
        # no gift left: the gift button can't reach the 2 sellable units
        await db.users.update_one({"id": "u"}, {"$set": {"active_resource_buffs": []}})
        with pytest.raises(HTTPException):
            await act("neuro_core_tutorial", current_user=U)
        assert (await db.users.find_one({"id": "u"}))["resources"]["neuro_core"] == 2
        # the resource's own card (base id) still switches the sellable unit on
        await act("neuro_core", current_user=U)
        assert (await db.users.find_one({"id": "u"}))["resources"]["neuro_core"] == 1
    run(go())
