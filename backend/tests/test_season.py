"""Seasons (backend/season.py): points only for real money on what the project earns, the pool from all charges,
invited friends with conditions, prizes to the main balance and skins.

    cd backend && python -m pytest tests/test_season.py -q
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

mongomock_motor = pytest.importorskip("mongomock_motor")
import ledger  # noqa: E402
import season as se  # noqa: E402
import skin_perks  # noqa: E402

NOW = datetime.now(timezone.utc)


def run(c):
    return asyncio.run(c)


async def settle():
    for _ in range(5):
        await asyncio.sleep(0.02)


async def _db(cfg=None, start=None, end=None, users=("a", "b", "c"), skins=()):
    db = mongomock_motor.AsyncMongoMockClient()["season"]
    for g in skins:
        await db.business_skins.insert_one({"group_key": g, "group_name": g.title(), "business_type": "helios", "level": 0, "image": "x"})
    se.init(db)
    se._forget_active()
    await se.ensure_indexes(db)
    for u in users:
        await db.users.insert_one({"id": u, "username": f"p_{u}", "bonus_balance": 0.0, "balance_ton": 0.0,
                                   "created_at": (NOW - timedelta(days=400)).isoformat()})
    base = se.new_year_template()
    c = {**base, "starts_at": (start or NOW - timedelta(days=1)).isoformat(),
         "ends_at": (end or NOW + timedelta(days=10)).isoformat(), **(cfg or {})}
    s = {"id": "s1", **(await se.clean_config(db, c, base)), "status": "published", "revenue_real_ton": 0.0}
    await db.seasons.insert_one(dict(s))
    return db


async def end_now(db):
    """The season ends right now (after the actions the test made, which are stamped with the real clock)."""
    await db.seasons.update_one({"id": "s1"}, {"$set": {"ends_at": datetime.now(timezone.utc).isoformat(),
                                                          "starts_at": (NOW - timedelta(days=3)).isoformat()}})
    se._forget_active()


async def row(db, uid):
    return await db.season_points.find_one({"season_id": "s1", "user_id": uid}) or {}


def test_points_only_for_the_real_part_and_the_pool_grows_from_every_charge():
    async def go():
        db = await _db()
        await ledger.record(db, "repair", 2.0, real_ton=0.5, user_id="a", ref="b1")          # 0.5 GRAM real → 50
        await ledger.record(db, "repair", 1.0, real_ton=0.0, user_id="a", ref="b1")          # bonus only → 0
        await ledger.record(db, "market_tax", 0.3, real_ton=0.3, user_id="b", ref="l1")      # pool only, no points
        await ledger.record(db, "founder_pass_sale", 30.0, user_id="c", ref="fp")            # an investment: nothing
        await ledger.record(db, "state_purchase", 1.0, user_id="c", ref="x")                 # «out»: nothing
        await settle()
        assert (await row(db, "a"))["points"] == 50 and (await row(db, "a"))["by_source"] == {"repair": 50}
        assert await row(db, "b") == {} and await row(db, "c") == {}
        s = await db.seasons.find_one({"id": "s1"})
        assert abs(s["revenue_real_ton"] - 0.8) < 1e-9 and abs(se.pool_ton(s) - 0.16) < 1e-9     # 20 % of 0.5 + 0.3
        assert abs(await se.recount_revenue(db, s) - 0.8) < 1e-9
    run(go())


def test_rate_and_switched_off_sources():
    async def go():
        db = await _db({"sources": {**{k: {"on": False, "rate": 100} for k in se.SOURCES},
                                    "business_upgrade": {"on": True, "rate": 250}}})
        await ledger.record(db, "business_upgrade", 2.0, real_ton=2.0, user_id="a", ref="b1")   # 2 GRAM × 250
        await ledger.record(db, "repair", 1.0, user_id="a", ref="b1")                          # switched off
        await settle()
        assert (await row(db, "a"))["points"] == 500
    run(go())


def test_market_deal_gives_both_sides_points_but_not_one_person_and_not_the_city():
    async def go():
        db = await _db()
        await se.on_market(db, "t1", "a", "b", 1.0, 0.4)                    # the buyer paid 0.4 real
        await se.on_market(db, "t1", "a", "b", 1.0, 0.4)                    # the same deal again: once
        await se.on_market(db, "t2", "a", "CITY_MARKET", 1.0, 1.0)          # bought from the City: buyer only
        await db.user_devices.insert_many([{"user_id": "b", "kind": "id", "dev": "d"}, {"user_id": "c", "kind": "id", "dev": "d"}])
        await se.on_market(db, "t3", "c", "b", 5.0, 5.0)                    # one device on both sides: nothing
        await se.on_market(db, "t4", "a", "a", 5.0, 5.0)                    # oneself: nothing
        assert (await row(db, "a"))["by_source"] == {"market_buy": 140}
        assert (await row(db, "b"))["by_source"] == {"market_sell": 40}
        assert await row(db, "c") == {}
    run(go())


def test_nothing_counts_before_the_start_or_after_the_end():
    async def go():
        db = await _db(start=NOW + timedelta(days=1), end=NOW + timedelta(days=5))
        await ledger.record(db, "repair", 1.0, user_id="a", ref="b1")
        await settle()
        assert await row(db, "a") == {} and (await db.seasons.find_one({"id": "s1"}))["revenue_real_ton"] == 0
        await db.seasons.update_one({"id": "s1"}, {"$set": {"starts_at": (NOW - timedelta(days=9)).isoformat(),
                                                              "ends_at": (NOW - timedelta(seconds=1)).isoformat()}})
        se._forget_active()
        await se.on_market(db, "t9", "a", "b", 1.0, 1.0)
        assert await row(db, "a") == {}
    run(go())


async def _friend(db, uid="f", ref="a", joined=None):
    await db.users.insert_one({"id": uid, "username": "friend", "referrerId": ref, "bonus_balance": 0.0,
                               "created_at": (joined or NOW).isoformat()})


def test_a_friend_brings_points_only_after_the_conditions():
    async def go():
        db = await _db({"referral": {"on": True, "points_activation": 300, "share_pct": 50, "joined_in_season": True,
                                     "min_deposit_ton": 1.0, "min_spend_ton": 0.3}})
        await _friend(db)
        await ledger.record(db, "repair", 0.5, user_id="f", ref="x")             # 50 pts, no deposit yet
        await settle()
        assert (await row(db, "f"))["ref"]["state"] == "pending" and await row(db, "a") == {}
        await db.transactions.insert_one({"user_id": "f", "tx_type": "deposit", "status": "completed",
                                          "amount_ton": 1.0, "created_at": NOW.isoformat()})
        await ledger.record(db, "repair", 0.2, user_id="f", ref="y")             # +20 → met: 300 + 50 % of 70
        await settle()
        assert (await row(db, "f"))["ref"]["state"] == "active" and (await row(db, "f"))["points"] == 70
        a = await row(db, "a")
        assert a["points"] == 335 and a["by_source"] == {"referral": 335} and a["ref_friends"] == 1
        await ledger.record(db, "repair", 1.0, user_id="f", ref="z")             # +100 → +50 to the inviter
        await settle()
        assert (await row(db, "a"))["points"] == 385
    run(go())


def test_an_old_friend_or_one_device_brings_nothing():
    async def go():
        db = await _db({"referral": {"on": True, "points_activation": 300, "share_pct": 50, "joined_in_season": True,
                                     "min_deposit_ton": 0, "min_spend_ton": 0}})
        await _friend(db, "old", joined=NOW - timedelta(days=30))
        await _friend(db, "twin")
        await db.user_devices.insert_many([{"user_id": "twin", "kind": "id", "dev": "d"}, {"user_id": "a", "kind": "id", "dev": "d"}])
        await ledger.record(db, "repair", 1.0, user_id="old", ref="x")
        await ledger.record(db, "repair", 1.0, user_id="twin", ref="y")
        await settle()
        assert (await row(db, "old"))["ref"]["state"] == "none" and (await row(db, "twin"))["ref"]["state"] == "none"
        assert await row(db, "a") == {}
    run(go())


def test_payout_by_places_to_the_main_balance_with_minimum_skin_and_exclusion():
    async def go():
        db = await _db({"seed_ton": 10.0, "min_points": 50, "cap_to_spend": True,      # an old season's cap: ignored
                        "rewards": [{"from": 1, "to": 1, "pct_each": 40, "skin_group": "winter"},
                                    {"from": 2, "to": 3, "pct_each": 10, "skin_group": ""}]},
                       users=("a", "b", "c", "d"), skins=("winter",))
        await skin_perks.set_perk(db, "winter", "production_multiplier", 10)
        for uid, real in (("a", 3.0), ("b", 0.6), ("c", 0.3), ("d", 2.0)):
            await ledger.record(db, "business_upgrade", real, user_id=uid, ref=f"b-{uid}")
        await settle()
        await end_now(db)
        await db.season_points.update_one({"season_id": "s1", "user_id": "d"}, {"$set": {"disq": True}})
        rep = await se.pay(db, "s1", "admin")
        # charges 5.9 GRAM → pool 10 + 1.18; d is excluded: a 1st, b 2nd, c 3rd (30 points < 50: no prize)
        pool = 10 + 0.2 * 5.9
        a, b, c = [await db.users.find_one({"id": u}) for u in "abc"]
        assert abs(a["balance_ton"] - pool * 0.4) < 1e-6 and a["bonus_balance"] == 0     # the whole share, withdrawable
        assert abs(b["balance_ton"] - pool * 0.1) < 1e-6                                  # more than b spent: not cut
        assert c["balance_ton"] == 0                                                      # c under the minimum
        assert abs(a["total_income"] - pool * 0.4) < 1e-6
        out = await db.platform_ledger.find({"kind": "season_prize"}).to_list(10)
        assert len(out) == 2 and {e["dir"] for e in out} == {"out"}                       # the project's expense
        assert "winter" in a["available_skins"] and a["skin_perks"]["winter"]["effect_value"] == 1.1
        assert abs(rep["pool_ton"] - pool) < 1e-6
        assert rep["winners"] == 2 and (await db.seasons.find_one({"id": "s1"}))["status"] == "paid"
        with pytest.raises(HTTPException):
            await se.pay(db, "s1", "admin")                                               # never twice
        assert await db.transactions.count_documents({"tx_type": "season_prize"}) == 2
    run(go())


def test_settings_are_validated():
    async def go():
        db = await _db()
        base = se.new_year_template()
        with pytest.raises(HTTPException):          # 60 places × 2 % = 120 % of the pool
            await se.clean_config(db, {"rewards": [{"from": 1, "to": 60, "pct_each": 2}]}, base)
        with pytest.raises(HTTPException):          # overlapping places
            await se.clean_config(db, {"rewards": [{"from": 1, "to": 5, "pct_each": 1}, {"from": 5, "to": 9, "pct_each": 1}]}, base)
        with pytest.raises(HTTPException):          # a skin group that does not exist
            await se.clean_config(db, {"rewards": [{"from": 1, "to": 1, "pct_each": 1, "skin_group": "nope"}]}, base)
        with pytest.raises(HTTPException):          # no source chosen
            await se.clean_config(db, {"sources": {}}, base)
        c = await se.clean_config(db, {"starts_at": "2026-12-15T00:00", "ends_at": "2027-01-14T23:59"}, base)
        assert c["starts_at"] == "2026-12-14T21:00:00+00:00"                                # the admin's MSK time
    run(go())


def test_public_view_shows_my_place_prize_and_distance_to_the_prize_zone():
    async def go():
        db = await _db({"rewards": [{"from": 1, "to": 1, "pct_each": 50, "skin_group": ""}], "min_points": 0})
        await ledger.record(db, "repair", 2.0, user_id="a", ref="1")
        await ledger.record(db, "repair", 0.5, user_id="b", ref="2")
        await settle()
        v = await se.public_view(db, await db.seasons.find_one({"id": "s1"}, {"_id": 0}), "b")
        assert v["season"]["phase"] == "active" and [t["name"] for t in v["top"]] == ["p_a", "p_b"]
        assert v["me"]["place"] == 2 and v["me"]["to_prize_zone"] == 150.01
        assert {x["key"] for x in v["season"]["sources"]} == set(se.SOURCES)
    run(go())


def test_deals_with_one_player_count_without_a_limit_and_a_sale_is_not_spending():
    async def go():
        db = await _db({"pair_cap_ton": 1.0})                                # an old season's cap is ignored
        await se.on_market(db, "p1", "a", "b", 0.8, 0.8)
        await se.on_market(db, "p2", "b", "a", 0.5, 0.5)                    # back the other way: counts
        await se.on_market(db, "p2", "b", "a", 0.5, 0.5)                    # the same deal twice: not again
        await se.on_market(db, "p3", "a", "b", 1.0, 1.0)                    # past the old cap: still counts
        a, b = await row(db, "a"), await row(db, "b")
        assert a["by_source"] == {"market_buy": 180, "market_sell": 50}
        assert b["by_source"] == {"market_sell": 180, "market_buy": 50}
        assert abs(b["spent_real_ton"] - 0.5) < 1e-9                         # what b got for sales is not spending
    run(go())


def test_a_repaid_loan_is_not_a_charge_and_an_admin_inviter_gets_nothing():
    async def go():
        db = await _db({"referral": {"on": True, "points_activation": 300, "share_pct": 50, "joined_in_season": True,
                                     "min_deposit_ton": 0, "min_spend_ton": 0}})
        await ledger.record(db, "credit_repaid", 105.0, user_id="a", ref="cr1")
        await db.users.update_one({"id": "a"}, {"$set": {"is_admin": True}})
        await _friend(db, "f", ref="a")
        await ledger.record(db, "repair", 1.0, user_id="f", ref="x")
        await ledger.record(db, "repair", 1.0, user_id="f", ref="y")
        await settle()
        s = await db.seasons.find_one({"id": "s1"})
        assert abs(s["revenue_real_ton"] - 2.0) < 1e-9 and abs(await se.recount_revenue(db, s) - 2.0) < 1e-9
        assert (await row(db, "f"))["ref"]["state"] == "none" and await row(db, "a") == {}
    run(go())


def test_a_payout_cut_off_by_an_error_can_be_finished_without_paying_twice():
    async def go():
        db = await _db({"min_points": 0, "cap_to_spend": False,
                        "rewards": [{"from": 1, "to": 3, "pct_each": 10, "skin_group": ""}]})
        for uid, real in (("a", 3.0), ("b", 2.0), ("c", 1.0)):
            await ledger.record(db, "business_upgrade", real, user_id=uid, ref=f"b-{uid}")
        await settle()
        await end_now(db)
        class Flaky:                                         # the database goes away while b is being paid
            def __init__(self, real):
                self._real = real

            def __getattr__(self, name):
                return getattr(self._real, name)

            def __getitem__(self, name):
                return self._real[name]

            @property
            def users(self):
                users = self._real.users

                class Users:
                    def __getattr__(self, name):
                        return getattr(users, name)

                    async def update_one(self, flt, upd, *a, **k):
                        if flt.get("id") == "b" and "$inc" in upd:
                            raise RuntimeError("mongo went away")
                        return await users.update_one(flt, upd, *a, **k)
                return Users()
        with pytest.raises(RuntimeError):
            await se.pay(Flaky(db), "s1", "admin")
        assert (await db.seasons.find_one({"id": "s1"}))["status"] == "published"
        rep = await se.pay(db, "s1", "admin")
        prize = round(0.2 * 6.0 * 0.1, 6)
        for u in "abc":
            assert abs((await db.users.find_one({"id": u}))["balance_ton"] - prize) < 1e-9       # each exactly once
        assert rep["paid_ton"] == round(3 * prize, 6)                     # the whole payout (a was credited the first time)
        assert await db.transactions.count_documents({"tx_type": "season_prize"}) == 3
    run(go())


def test_equal_points_take_the_place_the_payout_gives():
    async def go():
        db = await _db({"rewards": [{"from": 1, "to": 1, "pct_each": 50, "skin_group": ""}], "min_points": 0})
        await ledger.record(db, "repair", 1.0, user_id="a", ref="1")
        await settle()
        await ledger.record(db, "repair", 1.0, user_id="b", ref="2")                        # the same, but later
        await settle()
        s = await db.seasons.find_one({"id": "s1"}, {"_id": 0})
        va, vb = await se.public_view(db, s, "a"), await se.public_view(db, s, "b")
        assert va["me"]["place"] == 1 and va["me"]["prize"]["eligible"]
        assert vb["me"]["place"] == 2 and not vb["me"]["prize"]["eligible"] and vb["me"]["prize"]["prize_ton"] == 0
    run(go())


def test_at_the_end_time_the_season_counts_results_and_gives_the_prizes_by_itself():
    async def go():
        db = await _db({"min_points": 0, "cap_to_spend": False, "seed_ton": 10.0,
                        "rewards": [{"from": 1, "to": 1, "pct_each": 30, "skin_group": "winter"},
                                    {"from": 2, "to": 2, "pct_each": 10, "skin_group": ""}]},
                       skins=("winter",))
        await skin_perks.set_perk(db, "winter", "production_multiplier", 10)
        await ledger.record(db, "repair", 2.0, user_id="a", ref="1")
        await ledger.record(db, "repair", 1.0, user_id="b", ref="2")
        await settle()
        end = datetime.now(timezone.utc) + timedelta(seconds=1.2)
        await db.seasons.update_one({"id": "s1"}, {"$set": {"ends_at": end.isoformat()}})
        sent = []

        class Mgr:
            async def broadcast(self, m):
                sent.append(m)
        task = asyncio.get_running_loop().create_task(se.run_auto_finish(db, Mgr()))
        try:
            await asyncio.sleep(0.6)
            assert (await db.seasons.find_one({"id": "s1"}))["status"] == "published"      # not before the end
            for _ in range(40):
                await asyncio.sleep(0.1)
                if (await db.seasons.find_one({"id": "s1"}))["status"] == "paid":
                    break
        finally:
            task.cancel()
        s = await db.seasons.find_one({"id": "s1"})
        assert s["status"] == "paid" and s["payout"]["by"] == "auto"
        assert (to := datetime.fromisoformat(s["paid_at"])) >= end and (to - end).total_seconds() < 1.5   # right at the end
        pool = 10 + 0.2 * 3.0
        a, b = [await db.users.find_one({"id": u}) for u in "ab"]
        assert abs(a["balance_ton"] - round(pool * 0.3, 6)) < 1e-9 and abs(b["balance_ton"] - round(pool * 0.1, 6)) < 1e-9
        assert "winter" in a["available_skins"] and a["skin_perks"]["winter"]["effect_value"] == 1.1
        assert {"type": "season_finished", "season_id": "s1"} in sent
        assert await se.finish_due(db) == []                                              # never twice
    run(go())


def test_auto_payout_off_waits_for_the_admin():
    async def go():
        db = await _db({"auto_payout": False})
        await ledger.record(db, "repair", 1.0, user_id="a", ref="1")
        await settle()
        await end_now(db)
        assert await se.finish_due(db) == [] and (await db.seasons.find_one({"id": "s1"}))["status"] == "published"
    run(go())


def test_the_admin_switch_turns_the_season_on_and_off():
    async def go():
        import httpx
        from fastapi import FastAPI
        db = await _db()
        app = FastAPI()
        app.include_router(se.create_season_router(db, lambda: None, lambda: {"id": "boss"}))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await ledger.record(db, "repair", 1.0, user_id="a", ref="1")
            await settle()
            assert (await row(db, "a"))["points"] == 100
            r = await c.post("/api/admin/seasons/s1/toggle", json={"on": False})
            assert r.status_code == 200 and r.json()["phase"] == "draft"
            assert (await c.get("/api/season/brief")).json()["season"] is None              # hidden from players
            await ledger.record(db, "repair", 1.0, user_id="a", ref="2")                    # off: nothing counts
            await settle()
            assert (await row(db, "a"))["points"] == 100
            assert (await c.delete("/api/admin/seasons/s1")).status_code == 400              # it has points
            r = await c.post("/api/admin/seasons/s1/toggle", json={"on": True})
            assert r.status_code == 200 and r.json()["phase"] == "active"
            await ledger.record(db, "repair", 1.0, user_id="a", ref="3")
            await settle()
            assert (await row(db, "a"))["points"] == 200
            await end_now(db)
            assert (await c.post("/api/admin/seasons/s1/toggle", json={"on": False})).status_code == 400   # ended
            s = await db.seasons.find_one({"id": "s1"})
            assert len(s["off_periods"]) == 1
            assert abs(await se.recount_revenue(db, s) - 2.0) < 1e-9          # the charge while it was off: not in the pool
    run(go())


def test_a_crash_right_after_the_money_is_credited_does_not_pay_twice():
    async def go():
        db = await _db({"min_points": 0, "cap_to_spend": False,
                        "rewards": [{"from": 1, "to": 2, "pct_each": 10, "skin_group": ""}]})
        for uid, real in (("a", 3.0), ("b", 2.0)):
            await ledger.record(db, "business_upgrade", real, user_id=uid, ref=f"b-{uid}")
        await settle()
        await end_now(db)
        real_users = db.users

        class Users:                                     # b's prize is written, then the process dies
            def __getattr__(self, name):
                return getattr(real_users, name)

            async def update_one(self, flt, upd, *a, **k):
                res = await real_users.update_one(flt, upd, *a, **k)
                if flt.get("id") == "b" and "$inc" in upd:
                    raise RuntimeError("killed")
                return res

        class Crashy:
            users = Users()

            def __getattr__(self, name):
                return getattr(db, name)

            def __getitem__(self, name):
                return db[name]
        with pytest.raises(RuntimeError):
            await se.pay(Crashy(), "s1", "auto")
        await se.pay(db, "s1", "auto")
        prize = round(0.2 * 5.0 * 0.1, 6)
        for u in "ab":
            assert abs((await db.users.find_one({"id": u}))["balance_ton"] - prize) < 1e-9       # exactly once each
        assert await db.transactions.count_documents({"tx_type": "season_prize"}) == 2
    run(go())


def test_a_friend_s_actions_at_the_same_moment_share_all_points_once():
    async def go():
        db = await _db({"referral": {"on": True, "points_activation": 300, "share_pct": 50, "joined_in_season": True,
                                     "min_deposit_ton": 0.0, "min_spend_ton": 0.3}})
        await _friend(db)
        s = await se.active_season(db)
        await asyncio.gather(*(se.add_points(db, "f", "repair", 0.5, f"k{i}", s) for i in range(6)))   # 6 × 50
        await asyncio.gather(*(se.add_points(db, "f", "repair", 0.1, f"m{i}", s) for i in range(4)))   # 4 × 10
        assert (await row(db, "f"))["points"] == 340
        assert (await row(db, "a"))["points"] == 300 + 170                    # activation + 50 % of every point, once
    run(go())


def test_a_failing_payout_is_retried_calmly():
    async def go():
        db = await _db()
        await end_now(db)
        assert await se._next_end_in(db) == se.FINISH_IDLE_S                  # past its end: not a busy loop
    run(go())


def test_building_city_pass_premium_and_an_alliance_give_no_points_but_fill_the_pool():
    async def go():
        db = await _db()
        for kind in ("business_build", "city_pass_premium", "alliance_create"):       # owner, 6 Dec 2026: no points
            await ledger.record(db, kind, 1.0, real_ton=1.0, user_id="a", ref=kind)
        await settle()
        assert await row(db, "a") == {}
        s = await db.seasons.find_one({"id": "s1"})
        assert abs(s["revenue_real_ton"] - 3.0) < 1e-9                                 # the pool still grows
        assert not {"business_build", "city_pass_premium", "alliance_create"} & set(s["sources"])
    run(go())


def test_a_prize_collection_is_shown_by_its_gram_bank():
    async def go():
        db = mongomock_motor.AsyncMongoMockClient()["season_preview"]
        await db.business_skins.insert_many([
            {"group_key": "ny", "group_name": "NEW YEAR", "business_type": "helios", "level": 0, "image": "/helios.webp"},
            {"group_key": "ny", "group_name": "NEW YEAR", "business_type": "gram_bank", "level": 2, "image": "/bank2.webp"},
            {"group_key": "ny", "group_name": "NEW YEAR", "business_type": "gram_bank", "level": 0, "image": "/bank.webp"},
            {"group_key": "ny", "group_name": "NEW YEAR", "business_type": "dex", "level": 0, "image": "/dex.webp"},
            {"group_key": "old", "group_name": "Old", "business_type": "dex", "level": 3, "image": "/dex3.webp"},
            {"group_key": "old", "group_name": "Old", "business_type": "casino", "level": 0, "image": "/casino.webp"},
        ])
        g = await se._skin_groups(db)
        assert g["ny"]["image"] == "/bank.webp"            # the Gram Bank of the collection, «any level» first
        assert g["old"]["image"] == "/casino.webp"         # no bank in it: a picture for any level
    asyncio.run(go())
