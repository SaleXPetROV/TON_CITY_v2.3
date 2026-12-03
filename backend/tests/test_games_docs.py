"""The «Игры» as the player's guide describes them (documentation/rewards/games.md): 9 games WITHOUT the Sorter,
no chests, XP for City Pass and the week's prizes; an ad for the XP only SOMETIMES (arcade `ad_chance_pct`).

    cd backend && python -m pytest tests/test_games_docs.py -q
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
import minigames as mg  # noqa: E402


@pytest.fixture
def world(monkeypatch):
    import core.notify as cn

    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(cn, "notify_user", quiet)
    db = mongomock_motor.AsyncMongoMockClient()[f"gdocs_{uuid.uuid4().hex[:6]}"]
    state = {"user": SimpleNamespace(id="u1", username="n_u1", is_admin=False)}
    admin = SimpleNamespace(id="adm", username="adm", is_admin=True)
    app = FastAPI()
    app.include_router(arcade.create_arcade_router(db, lambda: state["user"], lambda: admin))
    app.include_router(gh.create_games_hub_router(db, lambda: state["user"], lambda: admin))
    app.include_router(mg.create_minigames_router(db, lambda: state["user"], lambda: admin, None))
    c = TestClient(app)

    def call(coro_fn, *a, **k):
        return asyncio.run(coro_fn(*a, **k))
    call(db.users.insert_one, {"id": "u1", "username": "n_u1", "bonus_balance": 0.0, "balance_ton": 0.0})
    return c, db, call


def _arcade_on(c, call, db, ads=False, chance=None):
    body = {"enabled": True, "one_ad_max_xp": 100,
            "games": {"snake": {"enabled": True, "attempts_max": 4, "target_score": 400, "diffs": {"hard": {"xp": 20}}}}}
    if chance is not None:
        body["ad_chance_pct"] = chance
    assert c.put("/api/admin/arcade", json=body).status_code == 200
    if ads:
        call(db.admin_settings.update_one, {"type": "ads"},
             {"$set": {"type": "ads", "enabled": True, "monetag_zone_id": "1", "daily_ads_required": 1, "min_gap_sec": 0,
                       "verify_postback": False, "require_valued": False}}, upsert=True)


def _play(c, db, call, score=400):
    s = c.post("/api/arcade/snake/start", json={"difficulty": "hard"})
    assert s.status_code == 200, s.text
    sid = s.json()["session_id"]
    call(db.arcade_sessions.update_one, {"id": sid}, {"$set": {"created_at": (arcade._now() - timedelta(seconds=41)).isoformat()}})
    r = c.post(f"/api/arcade/session/{sid}/finish", json={"score": score, "duration_ms": 40000, "stats": {"food": score // 10}})
    assert r.status_code == 200, r.text
    return r.json()


def test_nine_games_without_the_sorter_by_default(world):
    c, db, call = world
    with c:
        _arcade_on(c, call, db)
        hub = c.get("/api/games/hub").json()
        ids = [g["id"] for g in hub["games"]]
        assert ids == arcade.GAMES and len(ids) == 9 and "sorter" not in ids
        assert hub["chests_enabled"] is False
        # the Sorter itself can't be started either
        assert c.post("/api/minigames/sorter/start").status_code == 403


def test_a_good_game_gives_no_chest_by_default(world):
    c, db, call = world
    with c:
        _arcade_on(c, call, db)                                  # ads off: the XP comes at once
        r = _play(c, db, call, score=400)                        # the best possible game
        assert r["xp"] == 20 and r["reward"]["status"] == "done"
        assert r["promo"]["counted"] and r["promo"]["chest"] is None and r["promo"]["opened_chests"] == []
        assert call(db.mg_user_containers.count_documents, {"user_id": "u1"}) == 0
        assert not (r["reward"].get("chest"))


def test_the_saved_settings_are_brought_to_the_guide_once(world):
    c, db, call = world
    with c:
        # settings saved before the guide changed: the Sorter and the chests on
        call(db.admin_settings.insert_one, {"type": "minigame_event", "sorter_enabled": True, "game_chests_enabled": True})
        assert call(mg.apply_docs_games_once, db) is True
        cfg = call(mg.get_config, db)
        assert cfg["sorter_enabled"] is False and cfg["game_chests_enabled"] is False
        # the admin switches the Sorter back on later: the migration never runs again
        call(db.admin_settings.update_one, {"type": "minigame_event"}, {"$set": {"sorter_enabled": True}})
        assert call(mg.apply_docs_games_once, db) is False
        assert call(mg.get_config, db)["sorter_enabled"] is True
        _arcade_on(c, call, db)
        assert c.get("/api/games/hub").json()["games"][0]["id"] == "sorter"


def test_an_ad_for_the_xp_only_sometimes(world, monkeypatch):
    c, db, call = world
    with c:
        assert arcade.DEFAULTS["ad_chance_pct"] == 50
        _arcade_on(c, call, db, ads=True, chance=0)              # ads on, but never asked: the XP at once
        r = _play(c, db, call)
        assert r["reward"]["no_ads"] and r["reward"]["status"] == "done" and r["reward"]["xp_credited"] == 20
        _arcade_on(c, call, db, ads=True, chance=100)            # asked after every game: the XP waits for the ad
        r = _play(c, db, call)
        assert not r["reward"]["no_ads"] and r["reward"]["status"] == "pending" and r["reward"]["xp_credited"] == 0
        call(db.arcade_rewards.update_one, {"id": r["reward"]["id"]}, {"$set": {"status": "done"}})   # (settled)
        # 50 %: the draw decides per game
        _arcade_on(c, call, db, ads=True, chance=50)
        monkeypatch.setattr(arcade.secrets, "randbelow", lambda n: 70)     # 70 ≥ 50 → no ad this time
        assert _play(c, db, call)["reward"]["no_ads"] is True
        monkeypatch.setattr(arcade.secrets, "randbelow", lambda n: 10)     # 10 < 50 → an ad
        assert _play(c, db, call)["reward"]["no_ads"] is False


def test_a_new_database_is_born_with_the_guide_and_keeps_the_admin_choice(world):
    c, db, call = world
    with c:
        assert call(mg.apply_docs_games_once, db) is False                    # nothing to bring: the defaults are the guide's
        cfg = call(mg.get_config, db)
        assert cfg["sorter_enabled"] is False and cfg["game_chests_enabled"] is False
        # the admin switches the chests on (a save of the settings) — the next start of the server keeps it
        call(db.admin_settings.update_one, {"type": "minigame_event"}, {"$set": {"game_chests_enabled": True}})
        assert call(mg.apply_docs_games_once, db) is False
        assert call(mg.get_config, db)["game_chests_enabled"] is True
