"""Games: the whole week — play → the week ends by itself (Monday 00:00 MSK) → top-5 prizes on the bonus balance,
exactly once, even when a run is cut in the middle → the next week starts from zero → the admin report of every week
(leaders and what each got). Plus: no game crashes the server on a broken / hostile finish.

    cd backend && python -m pytest tests/test_games_week_cycle.py -q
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


def run(c):
    return asyncio.run(c)


@pytest.fixture
def db(monkeypatch):
    import core.notify as cn
    sent = []

    async def fake_notify(db_, user, title, message, **k):
        sent.append((user, k.get("i18n_key"), k.get("i18n_vars")))
    monkeypatch.setattr(cn, "notify_user", fake_notify)
    d = mongomock_motor.AsyncMongoMockClient()[f"wk_{uuid.uuid4().hex[:6]}"]
    d.sent = sent
    return d


def _fill(db, game, week, rows):
    async def go():
        for uid, best, at in rows:
            if not await db.users.find_one({"id": uid}):
                await db.users.insert_one({"id": uid, "username": f"n_{uid}", "bonus_balance": 0.0, "balance_ton": 0.0})
            await mr.set_best(db, uid, gh.board_id(game, week), best, at=at)
    run(go())


def test_week_ends_by_itself_pays_once_and_the_next_week_starts_from_zero(db):
    now = arcade._now()
    w = gh.week_id(now)
    nxt = now + timedelta(days=7)
    # 10 players in the snake: all five places are paid; 3 players in 2048: only place 1
    _fill(db, "snake", w, [(f"s{i}", 1000 - i * 50, f"2026-01-01T00:00:{i:02d}") for i in range(10)])
    _fill(db, "g2048", w, [("s0", 5000, "a"), ("s1", 9000, "b"), ("x9", 100, "c")])
    # the week is not over → nothing is paid
    assert run(gh.finalize_weeks(db, now))["awarded"] == 0
    # Monday 00:00 MSK has passed → the scheduled job pays (5 snake + 1 g2048)
    assert run(gh.finalize_weeks(db, nxt))["awarded"] == 6
    bal = {u["id"]: round(u.get("bonus_balance", 0) * 1000) for u in run(db.users.find({}).to_list(None))}
    assert [bal[f"s{i}"] for i in range(6)] == [1000, 600 + 1000, 400, 250, 150, 0]     # s1 also won 2048 (1000)
    assert bal["s0"] == 1000 and bal["x9"] == 0                                        # 2048: 3 players → only place 1
    tx = run(db.transactions.find({"tx_type": "minigame_prize"}).to_list(None))
    assert len(tx) == 6 and all(t["bonus"] for t in tx)
    assert sum(1 for s in db.sent if s[1] == "game_week_prize") == 6
    # again (the job runs every 10 minutes) → nothing more
    assert run(gh.finalize_weeks(db, nxt + timedelta(minutes=10)))["awarded"] == 0
    rec = run(db.mg_campaigns.find_one({"id": f"week:{w}"}))
    assert rec["finished_at"] and rec["total_city"] == pytest.approx(2400 + 1000)
    snake = rec["games"]["snake"]
    assert snake["players"] == 10 and snake["paid_places"] == 5
    assert [(x["place"], x["username"], x["best"], x["city"]) for x in snake["leaders"][:6]] == [
        (1, "n_s0", 1000, 1000), (2, "n_s1", 950, 600), (3, "n_s2", 900, 400), (4, "n_s3", 850, 250), (5, "n_s4", 800, 150),
        (6, "n_s5", 750, 0)]
    # the next week starts from zero: a new board
    w2 = gh.week_id(nxt)
    assert w2 != w
    assert run(mr.week_best(db, "s0", gh.board_id("snake", w2))) == 0


def test_a_run_cut_in_the_middle_is_finished_without_paying_twice(db):
    now = arcade._now()
    w = gh.week_id(now)
    _fill(db, "snake", w, [(f"p{i}", 500 - i, f"t{i}") for i in range(10)])
    # an earlier run claimed the week and paid place 1, then the server stopped
    run(db.mg_campaigns.insert_one({"id": f"week:{w}", "week": w, "started_at": "x"}))
    run(db.mg_week_payouts.insert_one({"id": f"{w}:snake:1", "week": w, "game": "snake", "place": 1, "user_id": "p0",
                                       "city": 1000.0, "status": "paid"}))
    run(db.users.update_one({"id": "p0"}, {"$set": {"bonus_balance": 1.0}}))
    assert run(gh.finalize_weeks(db, now + timedelta(days=7)))["awarded"] == 4               # places 2–5 only
    assert run(db.users.find_one({"id": "p0"}))["bonus_balance"] == pytest.approx(1.0)       # not paid twice
    assert run(db.users.find_one({"id": "p1"}))["bonus_balance"] == pytest.approx(0.6)
    assert run(db.mg_campaigns.find_one({"id": f"week:{w}"}))["finished_at"]


def test_admin_report_of_every_week_and_the_page(db):
    now = arcade._now()
    w = gh.week_id(now)
    _fill(db, "snake", w, [("a", 300, "1"), ("b", 200, "2"), ("c", 100, "3"), ("d", 50, "4")])
    run(db.users.update_one({"id": "a"}, {"$set": {"username": "</script><b>x"}}))          # a hostile nickname
    rep = run(gh.week_report(db, {}))
    live = rep["weeks"][0]
    assert live["live"] and live["games"]["snake"]["leaders"][0]["city"] == 1000 and live["total_city"] == 1600
    run(gh.finalize_weeks(db, now + timedelta(days=7)))
    # a week later: the finished week is in the report with what was paid
    import core.timeutil as tu
    rep = run(gh.week_report(db, {}))
    done = next(x for x in rep["weeks"] if x["week"] == w and not x["live"])
    assert done["finished_at"] and done["total_city"] == 1600 and len(done["payouts"]) == 2
    assert tu  # noqa
    # the page for the admin: opens on its own, the data is inside and a nickname can't break out of the script
    admin = SimpleNamespace(id="adm", username="adm", is_admin=True)
    app = FastAPI()
    app.include_router(gh.create_games_hub_router(db, lambda: admin, lambda: admin))
    with TestClient(app) as c:
        r = c.get("/api/admin/games/week-report.html")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        body = r.text
        assert "Игры — отчёт по неделям" in body and "</script><b>x" not in body and "<\\/script><b>x" in body
        assert c.get("/api/admin/games/week-report").json()["weeks"][0]["live"]


@pytest.mark.parametrize("game", arcade.GAMES)
def test_no_game_crashes_on_a_broken_finish(db, game):
    """Whatever the app sends at the end of a game, the server answers (rejects) — never a 500."""
    state = {"user": SimpleNamespace(id="u", username="u", is_admin=False)}
    admin = SimpleNamespace(id="adm", username="adm", is_admin=True)
    app = FastAPI()
    app.include_router(arcade.create_arcade_router(db, lambda: state["user"], lambda: admin))
    bodies = [{}, {"score": "abc"}, {"score": -5, "stats": "x"}, {"score": 10 ** 12, "duration_ms": -1},
              {"stats": {"food": None, "pairs": "x", "moves": [], "boards": {}}}, {"answers": "x"}, {"answers": [{"a": "x"}]},
              {"rounds": "x"}, {"rounds": [{"moves": ["a", 99, None]}]}, {"score": 1, "stats": None, "rounds": None, "answers": None}]
    with TestClient(app, raise_server_exceptions=False) as c:
        run(db.users.insert_one({"id": "u", "username": "u"}))
        c.put("/api/admin/arcade", json={"enabled": True, "games": {game: {"enabled": True, "attempts_max": 50, "free_play": True}}})
        for body in bodies:
            s = c.post(f"/api/arcade/{game}/start", json={"difficulty": "hard", "free": True})
            assert s.status_code == 200, s.text
            sid = s.json()["session_id"]
            run(db.arcade_sessions.update_one({"id": sid}, {"$set": {"created_at": (arcade._now() - timedelta(seconds=30)).isoformat()}}))
            r = c.post(f"/api/arcade/session/{sid}/finish", json=body)
            assert r.status_code < 500, (game, body, r.status_code, r.text[:300])


def test_the_sorter_never_crashes_on_broken_taps(db):
    import minigames as mg
    me = SimpleNamespace(id="u", username="u", is_admin=False)
    app = FastAPI()
    app.include_router(mg.create_minigames_router(db, lambda: me, lambda: {"id": "adm"}, None))
    run(db.users.insert_one({"id": "u", "username": "u"}))
    run(db.admin_settings.insert_one({"type": "arcade", "enabled": True}))
    run(db.admin_settings.update_one({"type": "minigame_event"}, {"$set": {"sorter_enabled": True}}, upsert=True))
    bad = [None, "x", 5, [None], [{"i": "a", "b": "b", "t": "c"}], [{"i": -1, "b": 99, "t": -5}],
           [{"i": 10 ** 9, "b": 0, "t": 10 ** 12}], [{}] * 5000]
    with TestClient(app, raise_server_exceptions=False) as c:
        for acts in bad:
            s = c.post("/api/minigames/sorter/start", json={})
            assert s.status_code == 200, s.text
            r = c.post("/api/minigames/sorter/finish", json={"session_id": s.json()["session_id"], "actions": acts})
            assert r.status_code < 500, (acts if not isinstance(acts, list) or len(acts) < 10 else "5000 empty", r.status_code, r.text[:200])
