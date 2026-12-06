"""Weekly leagues (backend/leagues.py).

    cd backend && python -m pytest tests/test_leagues.py -q
"""
import asyncio

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
import leagues as lg  # noqa: E402


def run(c):
    return asyncio.run(c)


async def _db(n=3, cfg=None):
    db = mongomock_motor.AsyncMongoMockClient()["lg"]
    lg.init(db)
    lg._indexes_ready = False
    for i in range(n):
        await db.users.insert_one({"id": f"u{i}", "username": f"p{i}", "bonus_balance": 0.0})
    if cfg:
        await lg.save_config(db, cfg)
    return db


def test_activity_points_respect_per_action_and_daily_caps():
    async def go():
        db = await _db(1, {"caps": {"shift_start": 3}, "daily_points_cap": 20})
        for _ in range(5):
            await lg.add_activity(db, "u0", "shift_start")          # 2 pts each, 3 counted -> 6
        await lg.add_activity(db, "u0", "daily_goal")               # +10 -> 16
        await lg.add_activity(db, "u0", "daily_goal")               # +10 but day cap 20 -> +4
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["points"] == 20
    run(go())


def test_sales_fill_units_and_ton_boards_and_capped_points():
    async def go():
        db = await _db(1, {"caps": {"sale": 5}})
        await lg.add_sale(db, "u0", 40, 0.12)                      # 12 raw pts -> capped 5
        await lg.add_sale(db, "u0", 10, 0.05)                      # sale points cap reached
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["units_sold"] == 50 and abs(m["ton_sold"] - 0.17) < 1e-9 and m["points"] == 5
    run(go())


def test_linked_sales_do_not_count_but_the_city_purchase_does():
    async def go():
        import quests
        db = await _db(2)
        quests.init(db)
        await db.user_devices.insert_many([{"user_id": "u0", "kind": "id", "dev": "d"},   # one app storage = one person
                                           {"user_id": "u1", "kind": "id", "dev": "d"}])
        await quests.sale_event("u0", None, 10)                    # no value given: the quest only
        await quests.sale_event("u0", "u1", 10, ton=0.05)           # linked buyer
        await asyncio.sleep(0.05)
        assert await db.league_members.count_documents({"user_id": "u0", "units_sold": {"$gt": 0}}) == 0
        # «Город купил ваш лот»: counts like a sale to a player (units, GRAM after the tax, points)
        await quests.sale_event("u0", None, 490, ton=1.3328, earned=1.19952, city=True)
        await asyncio.sleep(0.05)
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["units_sold"] == 490 and abs(m["ton_sold"] - 1.19952) < 1e-9 and m["points"] == 50   # sale cap 50
    run(go())


def test_sale_points_come_from_the_days_sales_together():
    """Ten lots of 0.0099 GRAM = 0.099 GRAM → 9 points (each lot alone used to give 0)."""
    async def go():
        db = await _db(1)
        for _ in range(10):
            await lg.add_sale(db, "u0", 3, 0.0099)
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["points"] == 9 and m["units_sold"] == 30
        await lg.add_sale(db, "u0", 1, 0.0012)                     # 0.1002 → 10
        assert (await db.league_members.find_one({"user_id": "u0"}))["points"] == 10
    run(go())


def test_groups_split_linked_accounts_and_respect_size():
    async def go():
        db = await _db(5, {"group_size": 2, "promote_count": 1, "relegate_count": 1})
        await db.fingerprints.insert_many([{"user_id": "u0", "visitor_id": "d"}, {"user_id": "u1", "visitor_id": "d"}])
        for i in range(5):
            await lg.ensure_member(db, f"u{i}")
        g0 = (await db.league_members.find_one({"user_id": "u0"}))["group_id"]
        g1 = (await db.league_members.find_one({"user_id": "u1"}))["group_id"]
        assert g0 != g1                                           # same device -> different groups
        async for g in db.league_groups.find({}):
            assert g["size"] <= 2
    run(go())


def test_finalize_pays_rewards_promotes_and_relegates():
    async def go():
        db = await _db(4, {"group_size": 4, "promote_count": 1, "relegate_count": 1,
                           "boards": {"points": {"enabled": True, "rewards_city": [300, 100]},
                                      "units_sold": {"enabled": True, "rewards_city": [50]},
                                      "ton_sold": {"enabled": False, "rewards_city": []}},
                           "shield_top_n": 1})
        for i, pts in enumerate([40, 30, 20, 0]):
            await lg.ensure_member(db, f"u{i}")
            await db.league_members.update_one({"user_id": f"u{i}"}, {"$set": {"points": pts}})
        await db.league_members.update_one({"user_id": "u2"}, {"$set": {"units_sold": 99}})
        await db.users.update_one({"id": "u3"}, {"$set": {"league_division": 1}})
        await db.league_members.update_one({"user_id": "u3"}, {"$set": {"division": 1}})
        wk = lg.week_key()
        st = await lg.finalize_week(db, wk)
        assert st["groups"] == 1 and st["promoted"] == 1 and st["relegated"] == 1
        u = {x["id"]: x async for x in db.users.find({})}
        assert u["u0"]["league_division"] == 1                       # promoted
        assert u["u3"]["league_division"] == 0                       # relegated
        assert abs(u["u0"]["bonus_balance"] - 0.300) < 1e-9          # 1st on points
        assert abs(u["u1"]["bonus_balance"] - 0.100) < 1e-9
        assert abs(u["u2"]["bonus_balance"] - 0.050) < 1e-9          # 1st on units sold
        assert u["u0"].get("streak_shields") == 1
        # never paid twice
        st2 = await lg.finalize_week(db, wk)
        assert st2["groups"] == 0
    run(go())


def test_view_has_three_ratings_and_my_ranks():
    async def go():
        db = await _db(2)
        await lg.add_activity(db, "u0", "daily_goal")
        await lg.add_sale(db, "u1", 5, 0.02)
        v = await lg.group_view(db, "u0")
        assert set(v["standings"]) == {"points", "units_sold", "ton_sold"}
        assert v["me"]["ranks"]["points"] == 1
    run(go())


def test_admin_can_disable_a_rating_and_config_is_validated():
    async def go():
        db = await _db(1)
        cfg = await lg.save_config(db, {"boards": {"ton_sold": {"enabled": False}}})
        assert cfg["boards"]["ton_sold"]["enabled"] is False
        v = await lg.group_view(db, "u0")
        assert "ton_sold" not in v["boards"]
        for bad in ({"group_size": 1}, {"promote_count": 20, "relegate_count": 20}, {"promotion_board": "x"},
                    {"points": {"unknown": 1}}, {"promotion_board": "ton_sold"}):
            with pytest.raises(Exception):
                await lg.save_config(db, bad)
    run(go())


def test_rewards_list_accepts_comma_text():
    async def go():
        db = await _db(1)
        cfg = await lg.save_config(db, {"boards": {"points": {"rewards_city": "500, 250,100"}}})
        assert cfg["boards"]["points"]["rewards_city"] == [500, 250, 100]
    run(go())


def test_sales_board_counts_what_the_seller_earned_after_tax():
    """«Продажи, GRAM» = what the seller got (as in his history), not what the buyer paid with the sale tax in it."""
    async def go():
        db = await _db(1)
        await lg.add_sale(db, "u0", 10, 0.10, earned=0.095)          # a 5 % sale tax
        await lg.add_sale(db, "u0", 5, 0.05)                           # an old caller without `earned`: the sale value
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["units_sold"] == 15 and abs(m["ton_sold"] - 0.145) < 1e-9
        assert m["points"] == 15                                       # points still by the sale value (0.15 / 0.01)
    run(go())


def test_sale_event_passes_the_earnings_to_the_league(monkeypatch):
    import quests
    import city_pass
    got = {}
    monkeypatch.setattr(lg, "sale_bg", lambda uid, units, ton, earned=None: got.update(uid=uid, units=units, ton=ton, earned=earned))
    monkeypatch.setattr(city_pass, "sale_bg", lambda uid, ton: None)

    async def go():
        db = await _db(2)
        quests.init(db)
        quests._tpl_cache["items"] = []
        await quests.sale_event("u0", "u1", 3, unique="s1", ton=0.3, earned=0.27)
    run(go())
    assert got == {"uid": "u0", "units": 3, "ton": 0.3, "earned": 0.27}


def test_a_shared_phone_fingerprint_does_not_hide_a_sale():
    """Identical phone models share the FingerprintJS hash: a stranger's purchase must still count."""
    async def go():
        import quests
        db = await _db(2)
        quests.init(db)
        await db.fingerprints.insert_many([{"user_id": "u0", "visitor_id": "iphone"}, {"user_id": "u1", "visitor_id": "iphone"}])
        await quests.sale_event("u0", "u1", 30, ton=0.1, earned=0.09)
        await asyncio.sleep(0.05)
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["units_sold"] == 30 and abs(m["ton_sold"] - 0.09) < 1e-9
    run(go())


def test_recount_rebuilds_the_week_for_every_player_from_the_ledger():
    async def go():
        db = await _db(4)
        start, _ = lg.week_bounds(lg.week_key())
        now = max(start + lg.timedelta(seconds=1), lg._now() - lg.timedelta(minutes=10)).isoformat()   # this week, settled
        old = (lg._now() - lg.timedelta(days=8)).isoformat()            # last week: not this week's
        def tx(seller, buyer, units, ton, tax, when=now, **kw):
            return {"id": f"t{seller}{buyer}{units}{when}", "tx_type": "market_purchase", "status": "completed",
                    "seller_id": seller, "buyer_id": buyer, "resource_amount": units, "amount_ton": ton, "tax": tax,
                    "created_at": when, **kw}
        await db.users.update_one({"id": "u2"}, {"$set": {"wallet_address": "EQwallet-u2"}})
        await db.transactions.insert_many([
            tx("u0", "u1", 110, 0.2992, 0.02992),            # a stranger bought: counts (net 0.26928)
            tx("u0", "u3", 50, 0.1360, 0.0136),              # another one
            tx("u0", "CITY_MARKET", 490, 1.3328, 0.0, is_city_market=True),   # «Город купил ваш лот»: counts
            tx("u0", "MarketWhale", 40, 0.1, 0.01, is_admin_buyout=True),     # a buyout by the administration: counts
            tx("CITY_MARKET", "u0", 70, 0.2, 0.0),           # the City's own lot sold TO a player: not a sale of his
            tx("u0", "u2", 7, 0.02, 0.002),                  # u2 shares u0's device: one person, never counts
            tx("u0", "u1", 999, 9.0, 0.9, when=old),         # last week
            tx("EQwallet-u2", "u1", 12, 0.05, 0.005),        # an old lot stored under the seller's wallet: counts for u2
        ])
        await db.user_devices.insert_many([{"user_id": "u0", "kind": "id", "dev": "d"},
                                           {"user_id": "u2", "kind": "id", "dev": "d"}])
        # the live hooks lost everything / counted something wrong — a player who never opened the leagues included
        await lg.ensure_member(db, "u0")
        await db.league_members.update_one({"user_id": "u0"}, {"$set": {"units_sold": 3, "ton_sold": 0.5, "points": 7}})
        r = await lg.recount_sales(db)
        assert r["sellers"] == 2
        m0 = await db.league_members.find_one({"user_id": "u0"})
        # players 110 + 50, the City 490, a buyout 40 — not the linked twin, not last week
        assert m0["units_sold"] == 690 and abs(m0["ton_sold"] - (0.26928 + 0.1224 + 1.3328 + 0.09)) < 1e-9
        assert m0["points"] == 7 + 50                                     # today's sale points added (cap 50), never taken
        m2 = await db.league_members.find_one({"user_id": "u2"})          # joined by the recount
        assert m2["units_sold"] == 12 and abs(m2["ton_sold"] - 0.045) < 1e-9
        assert (await lg.recount_sales(db))["changed"] == 0              # nothing to fix the second time
        # due-check: the 10-minute job recounts the current week once per 30 min
        assert await lg.recount_current_if_due(db) is None
    run(go())


def test_recount_leaves_a_sale_of_this_very_moment_to_its_live_hook():
    """The ledger row is written before the live hook adds the sale: a recount in between must not count it twice."""
    async def go():
        db = await _db(2)
        await lg.ensure_member(db, "u0")
        await db.transactions.insert_one({"id": "t1", "tx_type": "market_purchase", "status": "completed",
                                          "seller_id": "u0", "buyer_id": "u1", "resource_amount": 30,
                                          "amount_ton": 0.1, "tax": 0.01, "created_at": lg._now().isoformat()})
        r = await lg.recount_sales(db)                                    # the hook has not landed yet
        assert r["left_for_later"] == 1 and r["changed"] == 0
        await lg.add_sale(db, "u0", 30, 0.1, earned=0.09)                 # now it lands
        m = await db.league_members.find_one({"user_id": "u0"})
        assert m["units_sold"] == 30 and abs(m["ton_sold"] - 0.09) < 1e-9 and m["points"] == 10
    run(go())


def test_sale_points_are_not_lost_when_other_activity_lands_meanwhile(monkeypatch):
    async def go():
        db = await _db(1)
        real = db.league_members.find_one
        calls = {"n": 0}

        async def racing_find_one(*a, **k):                              # a shift's points land after every read
            doc = await real(*a, **k)
            calls["n"] += 1
            if a and isinstance(a[1] if len(a) > 1 else None, dict) and any(x.startswith("daily.") for x in a[1]):
                await db.league_members.update_one({"user_id": "u0"}, {"$inc": {f"daily.{lg._day()}.points": 2, "points": 2}})
            return doc
        await lg.ensure_member(db, "u0")
        monkeypatch.setattr(db.league_members, "find_one", racing_find_one)
        got = await lg.add_sale(db, "u0", 10, 0.1)
        assert got == 10
    run(go())
