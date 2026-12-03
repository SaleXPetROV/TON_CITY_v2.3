"""Boosters inventory cap (boosters.py): at most 10; a booster that doesn't fit becomes an offer —
$CITY on the bonus balance instead (100 with VIP = Founder Pass / City Pass Premium, 50 without), or the booster once there is room; auto-exchange after 7 days.
Nothing is activated automatically.

    cd backend && python -m pytest tests/test_booster_cap.py -q
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
from fastapi import HTTPException  # noqa: E402

import boosters as bo  # noqa: E402


def run(c):
    return asyncio.run(c)


@pytest.fixture
def db(monkeypatch):
    import core.notify as cn
    sent = []

    async def fake_notify(db_, user, title, message, **k):
        sent.append(k.get("i18n_key"))
    monkeypatch.setattr(cn, "notify_user", fake_notify)
    d = mongomock_motor.AsyncMongoMockClient()["boost_cap"]
    d.sent = sent
    run(d.users.insert_one({"id": "u", "bonus_balance": 0.0, "resources": {"gold_bill": 50}}))
    return d


def test_cap_counts_items_and_gifts_not_own_resources(db):
    async def go():
        assert bo.BOOSTER_CAP == 10 and bo.SWAP_CITY_VIP == 100 and bo.SWAP_CITY_BASE == 50
        r = await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 8})
        assert r["stored"] == 8 and r["offers"] == []
        r = await bo.grant(db, "u", {"type": "t3", "resource": "neuro_core", "count": 1})   # a gift counts
        assert r["stored"] == 1
        r = await bo.grant(db, "u", {"type": "xp_x2", "hours": 12, "count": 3})            # 1 fits, 2 don't
        assert r["stored"] == 1 and len(r["offers"]) == 2
        u = await db.users.find_one({"id": "u"})
        assert bo.held_count(u) == 10                       # own gold_bill (50) does not count
        inv = await bo.inventory(db, "u")
        assert inv["capacity"] == {"used": 10, "max": 10} and len(inv["offers"]) == 2
        assert db.sent == ["booster_offer"]
    run(go())


def test_swap_without_vip_gives_50_city_once(db):
    async def go():
        await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 11})
        o = (await bo.pending_offers(db, "u"))[0]
        assert o["city"] == 50
        r = await bo.swap_offer(db, "u", o["id"])
        assert r["city"] == 50
        u = await db.users.find_one({"id": "u"})
        assert u["bonus_balance"] == pytest.approx(0.05)     # 50 $CITY = 0.05 in the balance unit
        with pytest.raises(HTTPException):                   # decided once
            await bo.swap_offer(db, "u", o["id"])
        tx = await db.transactions.find_one({"tx_type": "booster_swap"})
        assert tx["balance"] == "bonus" and tx["reward_city"] == 50
    run(go())


def test_vip_gets_100_city_decided_at_swap_time(db):
    import city_pass as cp
    import founder_pass as fp

    async def go():
        await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 13})       # 3 offers, no VIP yet
        inv = await bo.inventory(db, "u")
        assert inv["vip"] is False and inv["swap_city"] == 50
        # City Pass Premium of the current season → VIP: the waiting offers are now worth 100
        cp.init(db)
        cp._idx = False
        cfg = await cp.get_config(db)
        await db.city_pass_progress.insert_one({"user_id": "u", "season_id": cfg["season_id"], "premium": True})
        inv = await bo.inventory(db, "u")
        assert inv["vip"] is True and inv["swap_city"] == 100 and all(o["city"] == 100 for o in inv["offers"])
        r = await bo.swap_all(db, "u")
        assert r["swapped"] == 3 and r["city"] == 300
        assert (await db.users.find_one({"id": "u"}))["bonus_balance"] == pytest.approx(0.3)
        # an old season's premium is not VIP
        await db.city_pass_progress.update_one({"user_id": "u"}, {"$set": {"season_id": "old"}})
        assert await bo.swap_rate(db, "u") == 50
        # a Founder Pass holder is VIP
        fp.invalidate_perks("u")
        await db.founder_pass_holdings.insert_one({"id": "h", "user_id": "u", "tier_id": "x", "status": "active", "perks": {}})
        assert await bo.swap_rate(db, "u") == 100
        fp.invalidate_perks("u")
    run(go())


def test_claim_needs_a_free_slot(db):
    async def go():
        await bo.grant(db, "u", {"type": "repair_all", "count": 11})
        o = (await bo.pending_offers(db, "u"))[0]
        with pytest.raises(HTTPException) as e:
            await bo.claim_offer(db, "u", o["id"])
        assert e.value.detail == "boosters_full"
        assert (await bo.pending_offers(db, "u"))[0]["id"] == o["id"]      # still pending
        await bo.activate(db, "u", "repair_all")                           # free a slot (the player's choice)
        assert (await bo.claim_offer(db, "u", o["id"]))["ok"]
        u = await db.users.find_one({"id": "u"})
        assert u["boosters"]["repair_all"] == 10 and not await bo.pending_offers(db, "u")
    run(go())


def test_parallel_grants_never_pass_the_cap(db):
    async def go():
        await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 9})
        rs = await asyncio.gather(*[bo.grant(db, "u", {"type": "warehouse_guard", "hours": 24}) for _ in range(5)])
        assert sum(r["stored"] for r in rs) == 1 and sum(len(r["offers"]) for r in rs) == 4
        assert bo.held_count(await db.users.find_one({"id": "u"})) == 10
    run(go())


def test_undecided_offers_are_exchanged_automatically(db):
    async def go():
        await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 12})
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        await db.booster_offers.update_many({}, {"$set": {"expires_at": past}})
        assert await bo.expire_offers(db) == 1
        u = await db.users.find_one({"id": "u"})
        assert u["bonus_balance"] == pytest.approx(0.1) and not await bo.pending_offers(db, "u")   # 2 × 50 (no VIP)
        assert "booster_offer_expired" in db.sent
    run(go())


def test_starter_gift_over_the_cap_becomes_an_offer(db):
    async def go():
        await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 10})
        await db.users.update_one({"id": "u"}, {"$inc": {"resources.luck_chip_tutorial": 1}})   # the starter flow
        o = await bo.fit_starter_gift(db, "u", "luck_chip")
        assert o and o["kind"] == "t3" and o["resource"] == "luck_chip"
        u = await db.users.find_one({"id": "u"})
        assert u["resources"]["luck_chip_tutorial"] == 0 and bo.held_count(u) == 10
    run(go())


def test_minigame_booster_is_not_activated_automatically(db):
    import minigame_rewards as mr

    async def go():
        await db.mg_boosters.insert_one({"id": "b1", "effect": "auto_shift", "duration_hours": 24})
        doc = await mr.grant_booster(db, "u", "b1", "game")
        u = await db.users.find_one({"id": "u"})
        assert doc["status"] == "stored" and u["boosters"]["auto_shift_24h"] == 1
        assert not u.get("auto_shift_until")                 # nothing switched on
        await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 9})
        doc = await mr.grant_booster(db, "u", "b1", "game")  # full → an offer
        assert doc["status"] == "offer" and doc["offer_id"]
    run(go())


def test_city_pass_claim_returns_the_offers(db):
    import city_pass as cp

    async def go():
        cp.init(db)
        cp._idx = False
        cfg = await cp.get_config(db)
        await cp._progress(db, "u", cfg)
        await db.city_pass_progress.update_one({"user_id": "u"}, {"$set": {"xp": 160}})      # level 1
        await bo.grant(db, "u", {"type": "repair_all", "count": 10})                        # inventory full
        r = await cp.claim(db, "u", 1, "free")                                              # warehouse guard
        assert r["granted"][0]["stored"] == 0 and len(r["offers"]) == 1
        assert bo.held_count(await db.users.find_one({"id": "u"})) == 10
    run(go())


async def _full_with_offer(db, reward):
    await bo.grant(db, "u", {"type": "auto_shift", "hours": 24, "count": 10})     # the inventory is full
    r = await bo.grant(db, "u", reward)
    assert r["offers"]
    return r["offers"][0]


def test_activate_an_offer_right_away_needs_no_free_slot(db):
    async def go():
        o = await _full_with_offer(db, {"type": "warehouse_guard", "hours": 12})
        r = await bo.activate_offer(db, "u", o["id"])
        assert r["ok"] and r["key"] == "warehouse_guard_12h"
        u = await db.users.find_one({"id": "u"})
        assert u.get("decay_protected_until")                                  # the guard runs
        assert u["boosters"] == {"auto_shift_24h": 10}                        # nothing taken, nothing added
        assert (await db.booster_offers.find_one({"id": o["id"]}))["status"] == "activated"
        assert await bo.pending_offers(db, "u") == []
        with pytest.raises(HTTPException) as e:                                # decided once
            await bo.activate_offer(db, "u", o["id"])
        assert e.value.detail == "offer_closed"
    run(go())


def test_activate_an_offer_keeps_the_limit_of_two_effects(db):
    async def go():
        now = datetime.now(timezone.utc)
        o = await _full_with_offer(db, {"type": "xp_x2", "hours": 12})
        soon = (now + timedelta(hours=3)).isoformat()
        await db.users.update_one({"id": "u"}, {"$set": {"auto_shift_until": soon, "decay_protected_until": soon}})
        with pytest.raises(HTTPException) as e:
            await bo.activate_offer(db, "u", o["id"])
        assert e.value.status_code == 409 and e.value.detail == "boosters_limit"
        assert (await db.booster_offers.find_one({"id": o["id"]}))["status"] == "pending"   # still the player's choice
        rep = await _full_with_offer(db, {"type": "repair_all"})                            # instant: not counted
        assert (await bo.activate_offer(db, "u", rep["id"]))["ok"]
    run(go())


def test_activate_a_tier3_offer_switches_the_buff_on_without_a_warehouse_unit(db):
    async def go():
        o = await _full_with_offer(db, {"type": "t3", "resource": "neuro_core"})
        with pytest.raises(HTTPException) as e:                                # a buff needs a working business
            await bo.activate_offer(db, "u", o["id"])
        assert e.value.detail == "tutorial_buff_needs_business"
        assert (await db.booster_offers.find_one({"id": o["id"]}))["status"] == "pending"
        await db.businesses.insert_one({"id": "b1", "owner": "u", "business_type": "helios", "level": 1, "status": "active"})
        r = await bo.activate_offer(db, "u", o["id"])
        assert r["ok"] and r["result"]["buff"]["resource_id"] == "neuro_core"
        u = await db.users.find_one({"id": "u"})
        assert [b["resource_id"] for b in u["active_resource_buffs"]] == ["neuro_core"]
        assert "neuro_core_tutorial" not in (u.get("resources") or {})       # no unit was needed or taken
        assert u["resources"]["gold_bill"] == 50
    run(go())
