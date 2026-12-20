"""Group B fixes (ТЗ M3, M5, M9, M10, M16, L2, L4, L5, H4): behaviour beyond the acceptance tests.

Real transactions and races run on a throw-away database of the local replica set (GRAM_TEST_MONGO).
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent / "tz"))
from tzkit import assert_no_negatives, rs  # noqa: E402

UTC = timezone.utc


def _biz(bid, owner="u", level=1, durability=50, btype="helios"):
    now = datetime.now(UTC).isoformat()
    return {"id": bid, "business_type": btype, "level": level, "owner": owner, "durability": durability,
            "last_tick": now, "last_wear_update": now}


def _repair(db):
    from routes.repair import create_repair_router
    router = create_repair_router(db)
    return next(r.endpoint for r in router.routes if r.path.endswith("/repair"))


# ───────────────────────── M10 / M9: repair kits ─────────────────────────

def test_repair_kit_formula_rounds_down_and_scales():
    from business_config import calculate_repair_cost as crc
    assert crc("helios", 1, 50)["repair_kits"] == 0          # tier-1 L1 never needs a kit
    assert crc("helios", 1, 100)["repair_kits"] == 1
    assert crc("helios", 3, 50)["repair_kits"] == 1
    assert crc("helios", 10, 100)["repair_kits"] == 10


def test_repair_takes_declared_kits_atomically_and_refuses_without_them():
    from business_config import calculate_repair_cost as crc
    from core.models import User

    async def go(db):
        need = crc("helios", 4, 60)["repair_kits"]
        assert need == 2
        await db.users.insert_many([
            {"id": "u", "balance_ton": 5, "bonus_balance": 0, "resources": {"repair_kits": 3}},
            {"id": "v", "balance_ton": 5, "bonus_balance": 0, "resources": {"repair_kits": 1}}])
        await db.businesses.insert_many([_biz("bu", "u", level=4, durability=40),
                                         _biz("bv", "v", level=4, durability=40)])
        repair = _repair(db)
        results = await asyncio.gather(*(repair("bu", User(id="u")) for _ in range(10)), return_exceptions=True)
        ok = [r for r in results if isinstance(r, dict)]
        assert len(ok) == 1 and ok[0]["repair_kits_spent"] == need
        u = await db.users.find_one({"id": "u"})
        assert u["resources"]["repair_kits"] == 3 - need
        assert u["balance_ton"] == pytest.approx(5 - ok[0]["cost_paid"])
        rows = [r async for r in db.resource_transactions.find({"user_id": "u"})]
        assert len(rows) == 1 and rows[0]["amount"] == -need and rows[0]["resource_type"] == "repair_kits"
        tx = await db.transactions.find_one({"user_id": "u", "tx_type": "repair"})
        assert tx["details"]["repair_kits"] == need

        with pytest.raises(HTTPException) as e:
            await repair("bv", User(id="v"))
        assert e.value.status_code == 400 and e.value.detail["code"] == "repair_kits_required"
        v = await db.users.find_one({"id": "v"})
        assert (v["balance_ton"], v["resources"]["repair_kits"]) == (5, 1)
        assert (await db.businesses.find_one({"id": "bv"}))["durability"] == 40
        assert await assert_no_negatives(db) is None
    rs(go)


def test_repair_after_wear_change_is_repriced_not_lost(monkeypatch):
    """The tick moving durability between the quote and the commit makes the repair re-price, not fail."""
    from core.models import User
    import routes.repair as rr

    async def go(db):
        await db.users.insert_one({"id": "u", "balance_ton": 5, "bonus_balance": 0, "resources": {}})
        await db.businesses.insert_one(_biz("b", durability=70))
        repair = _repair(db)
        real_split = __import__("core.balance", fromlist=["x"]).debit_user_split
        state = {"n": 0}

        async def wearing_split(*a, **k):
            if state["n"] == 0:          # a tick wears the business while the first attempt is in flight
                state["n"] += 1
                await db.businesses.update_one({"id": "b"}, {"$set": {"durability": 69.5}})
            return await real_split(*a, **k)
        monkeypatch.setattr("core.balance.debit_user_split", wearing_split)
        res = await repair("b", User(id="u"))
        assert res["new_durability"] == 100
        assert (await db.businesses.find_one({}))["durability"] == 100
        assert await db.transactions.count_documents({"tx_type": "repair"}) == 1
    rs(go)


# ───────────────────────── M3 ─────────────────────────

def test_absolute_resource_overwrite_endpoint_is_retired(monkeypatch):
    import server

    async def go(db):
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_one({"id": "p", "resources": {"energy": 10}})
        with pytest.raises(HTTPException) as e:
            await server.update_user_resources("p", server.UserResourcesUpdate(resources={"energy": 0}),
                                               SimpleNamespace(id="adm"))
        assert e.value.status_code == 410 and e.value.detail == "use_admin_adjustment"
        assert (await db.users.find_one({}))["resources"]["energy"] == 10
    rs(go)


# ───────────────────────── M5 ─────────────────────────

def test_two_different_t3_buffs_in_parallel_both_activate():
    """The buff-list compare-and-set retries on a concurrent change instead of failing a legitimate activation."""
    from routes.buffs import activate_t3

    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"neuro_core": 1, "gold_bill": 1}})
        await db.businesses.insert_one({"id": "b", "owner": "u", "business_type": "helios", "level": 1})
        user = await db.users.find_one({"id": "u"}, {"_id": 0})
        a, b = await asyncio.gather(activate_t3(db, dict(user), "neuro_core"), activate_t3(db, dict(user), "gold_bill"))
        assert a["success"] and b["success"]
        u = await db.users.find_one({"id": "u"})
        assert u["resources"] == {"neuro_core": 0, "gold_bill": 0}
        assert sorted(x["resource_id"] for x in u["active_resource_buffs"]) == ["gold_bill", "neuro_core"]
    rs(go)


def test_spoilage_takes_at_most_what_is_left():
    import warehouse_spoilage as ws

    async def go(db):
        await db.users.insert_one({"id": "u", "resources": {"energy": 3, "biomass": 50}})
        taken = await ws.take_guarded(db, "u", {"energy": 5, "biomass": 7})
        assert taken == {"energy": 3, "biomass": 7}
        assert (await db.users.find_one({}))["resources"] == {"energy": 0, "biomass": 43}
    rs(go)


# ───────────────────────── M10: published sinks ─────────────────────────

def test_economy_config_publishes_only_live_sinks(monkeypatch):
    import server
    import warehouse_spoilage
    from business_config import get_business_full_stats

    async def go(db):
        monkeypatch.setattr(server, "db", db)
        await db.game_settings.insert_one({"type": warehouse_spoilage.SETTINGS_TYPE, "in_pct": 7.5, "over_pct": 30})
        cfg = await server.get_economy_config()
        assert cfg["midnight_decay_rate"] == pytest.approx(0.075)
        assert cfg["warehouse_spoilage"]["over_pct"] == 30
        assert "maintenance_costs" not in cfg
        assert get_business_full_stats("helios", 3)["costs"]["maintenance_daily_ton"] == 0
    rs(go)


# ───────────────────────── M16 ─────────────────────────

def test_ad_review_is_one_decision(monkeypatch):
    import httpx
    from fastapi import FastAPI
    import core.notify
    from routes.tasks import create_tasks_router

    async def go(db):
        notify = AsyncMock()
        monkeypatch.setattr(core.notify, "notify_user", notify)
        await db.users.insert_one({"id": "u", "bonus_balance": 0})
        await db.tasks.insert_one({"id": "ad", "action_type": "ad_tiktok", "reward_city": 100, "active": True})
        await db.task_ad_submissions.insert_many([
            {"id": "s1", "task_id": "ad", "user_id": "u", "status": "pending", "url": "https://example.invalid/1"},
            {"id": "s2", "task_id": "ad", "user_id": "u", "status": "pending", "url": "https://example.invalid/2"}])
        app = FastAPI()
        routers = create_tasks_router(db, lambda: SimpleNamespace(id="u"), lambda: SimpleNamespace(id="adm"))
        app.include_router(routers[0])
        app.include_router(routers[1])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api:
            rows = await asyncio.gather(*(api.post(f"/api/admin/tasks/ad-submissions/s1/{'approve' if i % 2 else 'reject'}")
                                          for i in range(20)))
            first = await api.post("/api/admin/tasks/ad-submissions/s2/reject")
            again = await api.post("/api/admin/tasks/ad-submissions/s2/reject")
            late = await api.post("/api/admin/tasks/ad-submissions/s2/approve")
        winners = {r.json()["status"] for r in rows if r.status_code == 200}
        assert len(winners) == 1                                   # approve OR reject, never both
        s1 = await db.task_ad_submissions.find_one({"id": "s1"})
        paid = (await db.users.find_one({}))["bonus_balance"]
        assert paid == pytest.approx(0.1 if s1["status"] == "approved" else 0)
        assert await db.transactions.count_documents({}) == (1 if s1["status"] == "approved" else 0)
        assert first.status_code == 200 and again.json() == first.json()
        assert late.status_code == 400
        assert (await db.task_ad_submissions.find_one({"id": "s2"}))["status"] == "rejected"
    rs(go)


# ───────────────────────── L2 ─────────────────────────

def test_disband_split_is_exact_and_deterministic():
    from alliances import split_treasury
    for n in (1, 3, 7, 100):
        ids = [f"m{i}" for i in range(n)]
        dep = {m: 1.0 / 3 + i * 0.07 for i, m in enumerate(ids)}
        shares = split_treasury(1000.01, ids, dep)
        assert round(sum(shares.values()) * 100) == 100001
        assert shares == split_treasury(1000.01, list(reversed(ids)), dep)
    assert split_treasury(0.02, ["a", "b", "c"], {}) == {"a": 0.01, "b": 0.01, "c": 0.0}
    assert split_treasury(0, ["a"], {}) == {}


def test_quest_cap_starts_over_on_a_new_day(monkeypatch):
    import quests

    async def go(db):
        monkeypatch.setattr(quests, "_DB", db)
        await db.users.insert_one({"id": "u", "quest_bonus_today": {"date": "2000-01-01", "city": 300}})
        got = await asyncio.gather(*(quests._reserve_daily_bonus("u", 100, 250) for _ in range(10)))
        assert sum(got) == 250 and max(got) <= 100
        assert (await db.users.find_one({}))["quest_bonus_today"] == {"date": quests.period_key("daily"), "city": 250}
    rs(go)


def test_alliance_deposit_reservation_is_released_when_unpaid():
    import alliances

    async def go(db):
        await db.admin_settings.insert_one({"type": "alliances", "deposit_daily_cap_city": 1000, "deposit_min_city": 10})
        await db.users.insert_one({"id": "u", "balance_ton": 0.5, "bonus_balance": 0.0})
        await db.alliances.insert_one({"id": "A", "tag": "T", "name": "A", "status": "active", "leader_id": "u",
                                       "treasury_city": 0, "members_count": 1})
        await db.alliance_members.insert_one({"user_id": "u", "alliance_id": "A", "role": "leader"})
        with pytest.raises(HTTPException):
            await alliances.deposit(db, "u", 900)                  # 0.9 GRAM > 0.5: refused, cap not eaten
        await alliances.deposit(db, "u", 400)
        m = await db.alliance_members.find_one({})
        assert m["deposit_days"][alliances._day()] == pytest.approx(400)
        assert (await db.alliances.find_one({}))["treasury_city"] == pytest.approx(400)
    rs(go)


# ───────────────────────── L4 ─────────────────────────

def _sh(**kw):
    return {"id": "sh", "contract_id": "c", "resource": "energy", "qty": 100.0, "qty_left": 100.0,
            "seller_id": "s", "buyer_id": "u", "status": "waiting_room", **kw}


def test_gate_cargo_spoils_like_overflow_per_utc_day_and_expires(monkeypatch):
    import deliveries
    from core import warehouse

    async def go(db):
        monkeypatch.setattr(warehouse, "room_for", AsyncMock(return_value=0.0))
        monkeypatch.setattr(deliveries, "_notify", AsyncMock())
        now = datetime(2026, 12, 18, tzinfo=UTC)
        await db.users.insert_one({"id": "u", "resources": {}})
        await db.shipments.insert_many([
            _sh(waiting_since=(now - timedelta(days=2, hours=3)).isoformat()),
            {**_sh(id="t3", resource="neuro_core", qty=5.0, qty_left=5.0),
             "waiting_since": (now - timedelta(days=3)).isoformat()},
            {**_sh(id="old"), "waiting_since": (now - timedelta(days=20)).isoformat()}])
        await deliveries.tick(db, now)
        await deliveries.tick(db, now + timedelta(minutes=1))      # the same day: nothing more spoils
        sh = await db.shipments.find_one({"id": "sh"})
        assert sh["qty_left"] == 64 and sh["gate_spoiled"] == 36    # 100 → 80 → 64 (−20 %/day, whole units)
        assert (await db.shipments.find_one({"id": "t3"}))["qty_left"] == 5      # tier 3 does not spoil
        old = await db.shipments.find_one({"id": "old"})
        assert old["status"] == "expired" and old["qty_left"] == 0
        journal = {r["_id"]: r["amount"] async for r in db.resource_transactions.find({})}
        assert journal == {"gate_spoilage:sh:" + (now - timedelta(hours=3)).isoformat(): -36,
                           "gate_expired:old": -100}
    rs(go)


def test_unload_race_of_speedup_and_tick_credits_once(monkeypatch):
    import deliveries
    from core import warehouse

    async def go(db):
        monkeypatch.setattr(warehouse, "room_for", AsyncMock(return_value=4.0))
        monkeypatch.setattr(deliveries, "_notify", AsyncMock())
        await db.users.insert_one({"id": "u", "resources": {}})
        sh = _sh(status="in_transit", qty=10.0, qty_left=10.0)
        await db.shipments.insert_one(dict(sh))
        out = await asyncio.gather(*(deliveries._unload(db, dict(sh), datetime.now(UTC)) for _ in range(10)))
        assert set(out) == {"waiting_room"}
        assert (await db.users.find_one({}))["resources"]["energy"] == 4
        assert (await db.shipments.find_one({}))["qty_left"] == 6
        assert await db.resource_transactions.count_documents({"type": "delivery_unload"}) == 1
    rs(go)


# ───────────────────────── L5 ─────────────────────────

def test_allocation_reserves_each_contract_once_and_honours_binding():
    from deliveries import allocate_feed
    need = {"h1": {"biomass": 10}, "h2": {"biomass": 10}, "h3": {"biomass": 10, "water": 5}}
    bs = [{"id": k} for k in need]

    def of(b):
        return need[b["id"]]
    one = [{"id": "c1", "resource_type": "biomass", "daily_amount": 10}]
    assert set(allocate_feed(one, bs, of)) == {"h1"}
    two = one + [{"id": "c2", "resource_type": "biomass", "daily_amount": 25}]
    assert set(allocate_feed(two, bs, of)) == {"h1", "h2"}          # 35 / 10 per business, h3 lacks water
    bound = [{"id": "c1", "resource_type": "biomass", "daily_amount": 10, "business_ids": ["h3"]},
             {"id": "c3", "resource_type": "water", "daily_amount": 5}]
    assert allocate_feed(bound, bs, of) == {"h3": {"c1": 10, "c3": 5}}
    halves = [{"id": "a", "resource_type": "biomass", "daily_amount": 6},
              {"id": "b", "resource_type": "biomass", "daily_amount": 6}]
    assert allocate_feed(halves, bs, of) == {"h1": {"a": 6, "b": 4}}  # two contracts combine, 2 left unused


def test_bind_contract_checks_owner_and_recipe():
    import deliveries

    async def go(db):
        await db.tender_contracts.insert_one({"id": "c1", "buyer_id": "u", "resource_type": "biomass", "status": "ACTIVE",
                                              "daily_amount": 1000})
        await db.businesses.insert_many([{"id": "h", "owner": "u", "business_type": "helios", "level": 1},
                                         {"id": "x", "owner": "z", "business_type": "helios", "level": 1}])
        with pytest.raises(deliveries.DeliveryError):
            await deliveries.bind_contract(db, "u", "c1", ["x"])
        with pytest.raises(deliveries.DeliveryError):
            await deliveries.bind_contract(db, "z", "c1", ["x"])
        assert (await deliveries.bind_contract(db, "u", "c1", ["h"]))["business_ids"] == ["h"]
        assert (await db.tender_contracts.find_one({}))["business_ids"] == ["h"]
        await deliveries.bind_contract(db, "u", "c1", [])
        assert "business_ids" not in await db.tender_contracts.find_one({})
    rs(go)


# ───────────────────────── H4 ─────────────────────────

def test_land_buy_missing_listing_is_404_sold_is_409(monkeypatch):
    import server

    async def go(db):
        monkeypatch.setattr(server, "db", db)
        await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
        await db.users.insert_one({"id": "u", "balance_ton": 5})
        await db.land_listings.insert_one({"id": "SOLD", "status": "sold", "price": 1, "seller_id": "s"})
        who = SimpleNamespace(id="u", wallet_address=None)
        with pytest.raises(HTTPException) as e:
            await server.buy_land_from_market(server.BuyLandRequest(listing_id="NOPE"), who)
        assert e.value.status_code == 404
        with pytest.raises(HTTPException) as e:
            await server.buy_land_from_market(server.BuyLandRequest(listing_id="SOLD"), who)
        assert e.value.status_code == 409
    rs(go)
