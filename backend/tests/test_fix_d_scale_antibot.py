"""Group D (ТЗ H5, H15, M19): commit-reveal of the Sorter, the chest budget of a device cluster, the referral
leaderboard without O(N²), paginated public lists with a whitelist DTO, the batched spoilage scan.
Runs on a throwaway database of the local replica set (GRAM_TEST_MONGO)."""
import asyncio
import hashlib
import os
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from motor.motor_asyncio import AsyncIOMotorClient


def rs(coro):
    url = os.environ.get("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("нужен GRAM_TEST_MONGO — локальный MongoDB")
    assert url.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:"))

    async def run():
        client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=3000)
        db = client["test_fix_d_" + uuid4().hex[:16]]
        try:
            return await coro(db)
        finally:
            await client.drop_database(db.name)
            client.close()
    return asyncio.run(run())


# ───────────────────────────── H5: commit-reveal ─────────────────────────────
def _sorter(db, monkeypatch, uid="u"):
    import games_hub
    import minigames
    monkeypatch.setattr(games_hub, "sorter_on", AsyncMock(return_value=True))

    async def me():
        return SimpleNamespace(id=uid)
    app = FastAPI()
    app.include_router(minigames.create_minigames_router(db, me, me))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def test_items_come_in_portions_not_ahead_of_time_and_the_seed_is_revealed_at_the_finish(monkeypatch):
    import minigames as mg
    import minigames_sorter as ms

    async def run(db):
        await db.users.insert_one({"id": "u"})
        async with _sorter(db, monkeypatch) as api:
            s = (await api.post("/api/minigames/sorter/start")).json()
            sid = s["session_id"]
            assert "seed" not in s and len(s["items"]) == mg.LEAD_ITEMS
            seed = (await db.minigame_sessions.find_one({"id": sid}))["seed"]
            assert s["commit"] == hashlib.sha256(f"{sid}:{seed}".encode()).hexdigest()
            assert [it["type"] for it in s["items"]] == [it["type"] for it in ms.make_items(seed)[:mg.LEAD_ITEMS]]
            # right after the start nothing beyond the lead is handed out — a bot cannot read the game ahead
            early = (await api.post("/api/minigames/sorter/items", json={"session_id": sid, "from": mg.LEAD_ITEMS})).json()
            assert early["items"] == [] and early["retry_ms"] > 0
            # 20 s later: up to 20000 // 400 + 30 = 80 items
            await db.minigame_sessions.update_one({"id": sid}, {"$set": {
                "started_at": (datetime.now(timezone.utc) - timedelta(seconds=20)).isoformat()}})
            got = (await api.post("/api/minigames/sorter/items", json={"session_id": sid, "from": 70})).json()["items"]
            assert [it["i"] for it in got] == list(range(70, 80))
            assert (await db.minigame_sessions.find_one({"id": sid}))["revealed"] == 80
            # a tap on an item never handed out does not count; the finish reveals the seed
            items = ms.make_items(seed)
            acts, t = [], 0
            for it in items[:120]:
                a = {"i": it["i"], "b": -1 if it["hazard"] else it["type"], "t": t + 400}
                t = a["t"] + ms.GAP_MS
                acts.append(a)
            await db.minigame_sessions.update_one({"id": sid}, {"$set": {
                "started_at": (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()}})
            r = (await api.post("/api/minigames/sorter/finish", json={"session_id": sid, "actions": acts})).json()
            assert r["seed"] == seed and r["commit"] == s["commit"]
            assert r["cleared"] == ms.score(seed, acts[:80])["cleared"] < ms.score(seed, acts)["cleared"]
            again = await api.post("/api/minigames/sorter/items", json={"session_id": sid, "from": 80})
            assert again.status_code == 409
    rs(run)


# ───────────────────────────── H5: risk cluster ─────────────────────────────
CFG = {"chests_per_day": 1, "chest_container_id": "c", "chest_min_stars": 2}


async def _chest_world(db, monkeypatch, users):
    from core import warehouse
    monkeypatch.setattr(warehouse, "user_warehouse", AsyncMock(return_value={"free": 10 ** 6}))
    await db.users.insert_many([{"id": u, "resources": {}} for u in users])
    await db.mg_containers.insert_one({"id": "c", "is_active": True, "rolls": 1,
                                       "rows": [{"kind": "resource", "resource": "energy", "weight": 1, "min": 5, "max": 5}]})


def test_one_ip_does_not_link_accounts_and_a_not_multi_group_keeps_its_own_budgets(monkeypatch):
    import minigame_rewards as mr

    async def run(db):
        await _chest_world(db, monkeypatch, ["a", "b", "c", "d"])
        # a and b only share an IP (ip_watch) — two honest players of one Wi-Fi: both get their chest
        await db.ip_events.insert_many([{"user_id": "a", "ip": "1.1.1.1"}, {"user_id": "b", "ip": "1.1.1.1"}])
        assert (await mr.game_chest(db, "a", "s1", 3, CFG, notify=None))["given"]
        assert (await mr.game_chest(db, "b", "s2", 3, CFG, notify=None))["given"]
        # c and d share a device (app storage id) but the admin marked the group «не мульти» (a family)
        await db.user_devices.insert_many([{"user_id": "c", "kind": "id", "dev": "D"}, {"user_id": "d", "kind": "id", "dev": "D"}])
        assert await mr.risk_cluster(db, "c") == {"c", "d"}
        await db.multi_account_reviews.insert_one({"key": "k", "user_ids": ["c", "d"], "decision": "not_multi"})
        assert (await mr.game_chest(db, "c", "s3", 3, CFG, notify=None))["given"]
        assert (await mr.game_chest(db, "d", "s4", 3, CFG, notify=None))["given"]
    rs(run)


def test_same_device_accounts_share_the_budget_even_racing(monkeypatch):
    import minigame_rewards as mr

    async def run(db):
        users = [f"x{i}" for i in range(6)]
        await _chest_world(db, monkeypatch, users)
        await db.user_devices.insert_many([{"user_id": u, "kind": "id", "dev": "FARM"} for u in users])
        res = await asyncio.gather(*(mr.game_chest(db, u, f"s{u}", 3, CFG, notify=None) for u in users))
        assert sum(1 for r in res if r["given"]) <= 1
        assert await db.mg_user_containers.count_documents({}) <= 1
        assert all(r["chests_today"] <= 1 for r in res)
        assert await db.mg_anomalies.count_documents({"reason": "cluster_chest_limit"}) >= 5
    rs(run)


# ───────────────────────────── H15: leaderboard ─────────────────────────────
FIELDS = ("referrerId", "partner_ref_id", "ref_by", "referrer_id", "invited_by")


def _brute(users, events, sort, campaign, include_partners):
    """The old meaning of the leaderboard, computed in Python."""
    rows = []
    for u in users:
        if not include_partners and u.get("b2b_is_partner"):
            continue
        total = sum(1 for v in users if any(v.get(f) == u["id"] for f in FIELDS))
        q = {e["user_id"] for e in events if e["referrer_id"] == u["id"] and e["type"] == "qualified_referral"
             and (campaign in (None, "_global_") or e.get("campaign_id") == campaign)
             and (include_partners or e.get("partner") is False)}
        rows.append({"user_id": u["id"], "total": total, "active": len(q)})
    k1, k2 = ("total", "active") if sort == "total" else ("active", "total")
    rows.sort(key=lambda r: (-r[k1], -r[k2], r["user_id"]))
    return rows


def test_leaderboard_matches_the_old_meaning_on_every_page_and_for_every_user():
    import promo_service as ps

    async def run(db):
        rnd = random.Random(7)
        users = []
        for i in range(120):
            u = {"id": f"u{i:03d}", "username": f"n{i}"}
            if i and rnd.random() < 0.8:
                u[rnd.choice(FIELDS)] = f"u{rnd.randrange(0, 30):03d}"
            if rnd.random() < 0.1:
                u[rnd.choice(FIELDS)] = f"u{rnd.randrange(0, 30):03d}"      # a second «who invited» field
            if rnd.random() < 0.05:
                u["b2b_is_partner"] = True
            users.append(u)
        events = [{"_id": f"e{j}", "type": "qualified_referral", "referrer_id": f"u{rnd.randrange(0, 40):03d}",
                   "user_id": f"u{rnd.randrange(0, 120):03d}", "campaign_id": rnd.choice(["c1", "c2"]),
                   "partner": rnd.random() < 0.1} for j in range(150)]
        await db.users.insert_many([dict(u) for u in users])
        await db.qualified_referrals.insert_many([dict(e) for e in events])
        for sort in ("active", "total"):
            for campaign, partners in (("_global_", True), ("c1", False)):
                want = _brute(users, events, sort, campaign, partners)
                got = []
                for off in range(0, 130, 25):
                    rows, total = await ps.compute_referrals_leaderboard(db, sort=sort, offset=off, limit=25,
                                                                         include_partners=partners, campaign_id=campaign)
                    assert total == len(want)
                    got += rows
                assert [(r["user_id"], r["total"], r["active"]) for r in got] == \
                       [(r["user_id"], r["total"], r["active"]) for r in want]
                assert [r["rank"] for r in got] == list(range(1, len(want) + 1))
        want = _brute(users, events, "active", "c1", False)
        for i, w in enumerate(want[::7]):
            st = await ps.compute_user_referral_stats(db, w["user_id"], sort="active", campaign_id="c1")
            assert st == {"rank": want.index(w) + 1, "active": w["active"], "total": w["total"]}, (i, w)
        partner = next(u for u in users if u.get("b2b_is_partner"))
        assert (await ps.compute_user_referral_stats(db, partner["id"], campaign_id="c1"))["rank"] is None
    rs(run)


# ───────────────────────────── M19: public lists ─────────────────────────────
def test_public_lists_page_by_cursor_filter_by_owner_and_hide_private_fields(monkeypatch):
    from server_parts import server
    from core import public_catalog

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        public_catalog.invalidate()
        await db.plots.insert_many([{"id": f"p{i:04d}", "x": i % 50, "y": i // 50, "price": 1.0, "zone": "outskirts",
                                     "owner": "w1" if i % 10 == 0 else None, "secret": "x"} for i in range(2500)])
        await db.businesses.insert_many([{"id": f"b{i:04d}", "plot_id": f"p{i:04d}", "owner": "w1" if i % 2 else "w2",
                                          "business_type": "helios", "level": 1, "storage": {"items": {"energy": 5}},
                                          "balance_ton": 3, "device_id": "D"} for i in range(1200)]
                                        + [{"id": "trial", "owner": "w1", "business_type": "helios", "is_trial": True}])
        seen, cursor = [], None
        while True:
            body = await server.get_all_plots(limit=5000, cursor=cursor)
            assert len(body["plots"]) <= public_catalog.MAX_LIMIT
            assert all("secret" not in p for p in body["plots"])
            seen += [p["id"] for p in body["plots"]]
            cursor = body["next_cursor"]
            if not cursor:
                break
        assert seen == sorted(seen) and len(seen) == len(set(seen)) == 2500
        mine = await server.get_all_plots(owner="w1")
        assert len(mine["plots"]) == 250 and mine["next_cursor"] is None
        window = await server.get_all_plots(x_min=0, x_max=4, y_min=0, y_max=1)
        assert len(window["plots"]) == 10
        biz = await server.get_all_businesses(limit=500, owner="w1")
        assert len(biz["businesses"]) == 500 and biz["next_cursor"]
        assert all(b["owner"] == "w1" and b["id"] != "trial" for b in biz["businesses"])
        assert not {"storage", "balance_ton", "device_id", "_id"} & set().union(*map(set, biz["businesses"]))
        rest = await server.get_all_businesses(limit=500, owner="w1", cursor=biz["next_cursor"])
        assert len(rest["businesses"]) == 100 and rest["next_cursor"] is None
    rs(run)


def test_spoilage_scan_walks_non_empty_warehouses_in_batches_with_projection(monkeypatch):
    import background_tasks as bt

    async def run(db):
        await db.users.insert_many([{"id": f"u{i:02d}", "resources": {"energy": i}} for i in range(1, 11)]
                                   + [{"id": "empty", "resources": {}}, {"id": "none"}, {"resources": {"energy": 1}}])
        got = [u["id"] async for u in bt._spoilage_candidates(db, batch=3)]
        assert got == [f"u{i:02d}" for i in range(1, 11)]
        assert all(set(u) <= set(bt.SPOILAGE_PROJECTION) for u in [x async for x in bt._spoilage_candidates(db, batch=4)])
    rs(run)
