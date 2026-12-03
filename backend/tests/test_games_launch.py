"""Games launch (arcade.py + games_hub.py): the week's list of leaders by the BEST game, prizes for places 1–5 on the
bonus balance only (place N needs ≥ 2×N players, one prize per device), a free game is not rated but its new record
can be rated for 200 $CITY, XP for every game played with an attempt, and the «no ad to show» fallback.

    cd backend && python -m pytest tests/test_games_launch.py -q
"""
import asyncio
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import arcade  # noqa: E402
import games_hub as gh  # noqa: E402
import minigame_rewards as mr  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    import core.notify as cn

    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(cn, "notify_user", quiet)
    db = mongomock_motor.AsyncMongoMockClient()[f"games_{uuid.uuid4().hex[:6]}"]
    state = {"user": None}
    admin = SimpleNamespace(id="adm", username="adm", is_admin=True)
    app = FastAPI()
    app.include_router(arcade.create_arcade_router(db, lambda: state["user"], lambda: admin))
    app.include_router(gh.create_games_hub_router(db, lambda: state["user"], lambda: admin))
    c = TestClient(app)

    def as_user(uid):
        state["user"] = SimpleNamespace(id=uid, username=f"n_{uid}", is_admin=False)

    def call(coro_fn, *a, **k):
        return asyncio.run(coro_fn(*a, **k))
    return c, db, as_user, call


def _play(c, db, call, game="snake", score=100, free=False):
    s = c.post(f"/api/arcade/{game}/start", json={"difficulty": "hard", "free": free})
    assert s.status_code == 200, s.text
    s = s.json()
    call(db.arcade_sessions.update_one, {"id": s["session_id"]},
         {"$set": {"created_at": (arcade._now() - timedelta(seconds=41)).isoformat()}})
    r = c.post(f"/api/arcade/session/{s['session_id']}/finish",
               json={"score": score, "duration_ms": 40000, "stats": {"food": score // 10}})
    assert r.status_code == 200, r.text
    return r.json()


def _setup(c, call, db, ads=False, attempts=4):
    c.put("/api/admin/arcade", json={"enabled": True, "one_ad_max_xp": 100, "ad_chance_pct": 100,
                                     "games": {"snake": {"enabled": True, "attempts_max": attempts, "regen_minutes": 120,
                                                         "target_score": 400, "diffs": {"hard": {"xp": 20}}}}})
    if ads:
        call(db.admin_settings.update_one, {"type": "ads"},
             {"$set": {"type": "ads", "enabled": True, "monetag_zone_id": "1", "daily_ads_required": 1, "min_gap_sec": 0,
                       "verify_postback": False, "require_valued": False}}, upsert=True)


def test_every_attempt_gives_xp_and_the_week_keeps_the_best_game(world):
    c, db, as_user, call = world
    with c:
        _setup(c, call, db)
        as_user("u1")
        call(db.users.insert_one, {"id": "u1", "username": "n_u1", "bonus_balance": 0.0, "balance_ton": 0.0})
        got = []
        for sc in (200, 400, 100, 300):                       # 4 attempts → 4 × XP (ads off: credited at once)
            r = _play(c, db, call, score=sc)
            got.append(r["xp"])
            assert r["reward"]["status"] == "done" and r["reward"]["xp_credited"] == r["xp"] > 0
        assert got == [10, 20, 5, 15]                          # 20 XP × score / target (400)
        prog = call(db.city_pass_progress.find_one, {"user_id": "u1"})
        assert prog["xp"] == sum(got)
        # the 5th game: no attempt left (one comes back in 2 h) → only a free game
        assert c.post("/api/arcade/snake/start", json={"difficulty": "hard"}).status_code == 429
        bid = gh.board_id("snake")
        doc = call(db.minigame_points.find_one, {"campaign_id": bid, "user_id": "u1"})
        assert doc["best"] == 400 and doc["points"] == 1000    # rating = best game; points = activity sum
        lb = c.get("/api/games/hub").json()
        snake = next(g for g in lb["games"] if g["id"] == "snake")
        assert snake["points"] == 400 and snake["place"] == 1


def test_free_game_record_can_be_rated_for_200_city(world):
    c, db, as_user, call = world
    with c:
        _setup(c, call, db, attempts=1)
        as_user("u2")
        # (bonus-first splitting is covered by core/balance tests; mongomock mis-handles that two-field update)
        call(db.users.insert_one, {"id": "u2", "username": "n_u2", "bonus_balance": 0.0, "balance_ton": 1.0})
        _play(c, db, call, score=300)                          # the only attempt: record 300
        low = _play(c, db, call, score=200, free=True)         # a free game below the record: no offer, not rated
        assert low["xp"] == 0 and not low["record_offer"]
        hi = _play(c, db, call, score=500, free=True)
        off = hi["record_offer"]
        assert off and off["score"] == 500 and off["price_city"] == 200 and off["current_best"] == 300
        bid = gh.board_id("snake")
        assert call(mr.week_best, db, "u2", bid) == 300        # not rated until paid
        r = c.post(f"/api/arcade/record-offer/{off['id']}/accept")
        assert r.status_code == 200 and r.json()["best"] == 500
        assert r.json()["from_real_city"] == pytest.approx(200)
        assert call(db.users.find_one, {"id": "u2"})["balance_ton"] == pytest.approx(0.8)
        assert c.post(f"/api/arcade/record-offer/{off['id']}/accept").status_code == 409          # paid once
        assert call(db.platform_ledger.find_one, {"kind": "arcade_record"})["ton"] == pytest.approx(0.2)
        # a newer offer that is no longer better → refused without charging
        off2 = _play(c, db, call, score=600, free=True)["record_offer"]
        call(mr.set_best, db, "u2", bid, 700)
        assert c.post(f"/api/arcade/record-offer/{off2['id']}/accept").json()["detail"] == "record_not_better"
        assert call(db.users.find_one, {"id": "u2"})["balance_ton"] == pytest.approx(0.8)
        # not enough money → 402, the offer stays open
        off3 = _play(c, db, call, score=900, free=True)["record_offer"]
        call(db.users.update_one, {"id": "u2"}, {"$set": {"balance_ton": 0.0, "bonus_balance": 0.0}})
        r = c.post(f"/api/arcade/record-offer/{off3['id']}/accept")
        assert r.status_code == 402 and r.json()["detail"]["missing"] == pytest.approx(200)
        assert call(db.arcade_record_offers.find_one, {"id": off3["id"]})["status"] == "pending"


def test_week_prizes_top5_bonus_only_two_players_per_place_one_per_device(world):
    c, db, as_user, call = world
    with c:
        bid = gh.board_id("snake")
        users = [f"p{i}" for i in range(1, 9)]
        for i, u in enumerate(users):                          # 8 players: places 1–4 are paid (place N needs 2×N)
            call(db.users.insert_one, {"id": u, "username": u, "bonus_balance": 0.0})
            call(db.minigame_points.insert_one, {"campaign_id": bid, "user_id": u, "points": 1, "best": 1000 - i * 100,
                                                 "best_at": f"2026-01-0{i + 1}"})
        call(db.fingerprints.insert_many, [{"user_id": "p1", "visitor_id": "dev"}, {"user_id": "p2", "visitor_id": "dev"}])
        cfg = {"arcade_prizes": {"snake": [{"from": 1, "to": 1, "kind": "city", "city": 1000},
                                          {"from": 2, "to": 2, "kind": "nft", "ref_id": "x"},      # old setting: ignored
                                          {"from": 2, "to": 9, "kind": "city", "city": 100}]}}
        assert gh.prizes_for(cfg, "snake")[-1]["to"] == 5
        wins = call(gh.week_payouts, db, cfg, "snake", gh.week_id())
        # p2 shares a device with p1 → skipped, the prize goes down the list
        assert [(w["place"], w["user_id"], w["prize"]["city"]) for w in wins] == [(1, "p1", 1000), (2, "p3", 100), (3, "p4", 100), (4, "p5", 100)]
        assert mr.paid_places(3) == 1 and mr.paid_places(10) == 5 and mr.paid_places(40) == 5


def test_no_ad_to_show_unlocks_the_xp_after_two_tries_a_few_times_a_day(world):
    c, db, as_user, call = world
    with c:
        _setup(c, call, db, ads=True)
        c.put("/api/admin/arcade", json={"nofill_grants_per_day": 1})
        as_user("u3")
        call(db.users.insert_one, {"id": "u3", "username": "n_u3"})
        r = _play(c, db, call, score=400)
        rid = r["reward"]["id"]
        assert r["reward"]["status"] == "pending" and r["reward"]["xp_credited"] == 0
        # no ad was watched → the next game is blocked
        assert c.post("/api/arcade/snake/start", json={"difficulty": "hard"}).status_code == 409
        first = c.post(f"/api/arcade/reward/{rid}/ad/nofill").json()
        assert not first["unlocked"] and first["tries"] == 1
        assert not c.post(f"/api/arcade/reward/{rid}/ad/nofill").json()["unlocked"]           # too soon: still 1 try
        tries = call(db.arcade_rewards.find_one, {"id": rid})["nofill_at"]
        call(db.arcade_rewards.update_one, {"id": rid},
             {"$set": {"nofill_at": [(arcade._now() - timedelta(seconds=30)).isoformat()] + tries[1:]}})
        ok = c.post(f"/api/arcade/reward/{rid}/ad/nofill").json()
        assert ok["unlocked"] and ok["reward"]["status"] == "done" and ok["reward"]["xp_credited"] == 20
        assert call(db.city_pass_progress.find_one, {"user_id": "u3"})["xp"] == 20
        # the next game starts; its «no fill» is not free any more today (limit 1)
        r2 = _play(c, db, call, score=400)
        rid2 = r2["reward"]["id"]
        c.post(f"/api/arcade/reward/{rid2}/ad/nofill")
        call(db.arcade_rewards.update_one, {"id": rid2},
             {"$set": {"nofill_at": [(arcade._now() - timedelta(seconds=30)).isoformat()]}})
        lim = c.post(f"/api/arcade/reward/{rid2}/ad/nofill").json()
        assert not lim["unlocked"] and lim["limit_reached"]
