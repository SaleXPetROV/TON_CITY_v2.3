"""Leaving an alliance: −5 % of the output of every business for 7 days, +5 % and a new week for every next exit inside
the running term, at 20 % no alliance until the end. A kick and a disbanding cost nothing."""
import asyncio
import datetime as dt
from decimal import Decimal

import pytest

import alliances as al
from core import production as p
from core.effects import leave_penalty, leave_penalty_mult
from tests.test_alliances import code, make, run, world  # noqa: F401  (the fixture)

NOW = dt.datetime.now(dt.timezone.utc)


def user(db, uid="u2"):
    return run(db.users.find_one({"id": uid}))


def shift(db, uid="u2", **delta):
    """Move the player's clocks back: the 24 h pause is over, the penalty has run for `delta`."""
    d = dt.timedelta(**delta)
    u = user(db, uid)
    sets = {"alliance_left_at": (dt.datetime.fromisoformat(u["alliance_left_at"]) - d).isoformat()}
    if u.get("alliance_leave_penalty"):
        pen = u["alliance_leave_penalty"]
        sets["alliance_leave_penalty"] = {**pen, "until": (dt.datetime.fromisoformat(pen["until"]) - d).isoformat()}
    run(db.users.update_one({"id": uid}, {"$set": sets}))


def leave(as_, uid="u2"):
    r = as_(uid).post("/api/alliances/me/leave")
    assert r.status_code == 200, r.text
    return r.json()["penalty"]


def days_left(pen):
    return (dt.datetime.fromisoformat(pen["until"]) - dt.datetime.now(dt.timezone.utc)).total_seconds() / 86400


def test_grows_5_10_15_20_then_blocks_and_ends(world):  # noqa: F811
    db, as_, sent, _ = world
    a = make(as_)
    for i, pct in enumerate((5, 10, 15, 20)):
        assert as_("u2").post(f"/api/alliances/{a['id']}/join").json()["status"] == "joined"
        me = as_("u2").get("/api/alliances/me").json()
        assert me["leave_next"] == {"pct": pct, "days": 7, "blocked": pct == 20}            # the warning = what happens
        assert (me["leave_penalty"] or {}).get("pct") == (pct - 5 or None)                   # it runs inside an alliance too
        assert leave(as_)["pct"] == pct
        pen = user(db)["alliance_leave_penalty"]
        assert pen["pct"] == pct and 6.99 < days_left(pen) <= 7                              # the week starts again
        if pct < 20:
            assert code(as_("u2").post(f"/api/alliances/{a['id']}/join")) == "rejoin_cooldown"
            shift(db, days=2)
    shift(db, days=2)                                                                        # 24 h are over, 5 days left
    until = user(db)["alliance_leave_penalty"]["until"]
    r = as_("u2").post(f"/api/alliances/{a['id']}/join")
    assert r.status_code == 403 and r.json()["detail"] == {"code": "leave_block", "until": until, "pct": 20}
    as_("u1").put("/api/alliances/me/settings", json={"join_mode": "request"})
    assert code(as_("u2").post(f"/api/alliances/{a['id']}/join")) == "leave_block"           # no request either
    assert run(db.alliance_requests.count_documents({"user_id": "u2"})) == 0
    before = user(db)["balance_ton"]
    assert code(as_("u2").post("/api/alliances", json={"name": "Own one", "tag": "OWN"})) == "leave_block"
    assert user(db)["balance_ton"] == before
    assert code(as_("u1").post("/api/alliances/me/invite", json={"username": "user2"})) == "player_leave_block"
    me = as_("u2").get("/api/alliances/me").json()
    assert me["leave_penalty"] == {"pct": 20, "until": until, "blocked": True}
    v = as_("u2").get(f"/api/alliances/{a['id']}").json()["viewer"]
    assert v["action"] is None and v["leave_penalty"]["blocked"]
    # the week is over: free to join, and the count starts from 5 % again
    shift(db, days=6)
    assert as_("u2").get("/api/alliances/me").json()["leave_penalty"] is None
    assert as_("u2").post(f"/api/alliances/{a['id']}/join").json()["status"] == "requested"
    rid = as_("u1").get("/api/alliances/me").json()["requests"][0]["id"]
    assert as_("u1").post(f"/api/alliances/me/requests/{rid}/accept").json()["status"] == "accepted"
    assert leave(as_)["pct"] == 5


def test_old_request_or_invite_does_not_pass_the_block(world):  # noqa: F811
    db, as_, _, _ = world
    a = make(as_, mode="request")
    as_("u2").post(f"/api/alliances/{a['id']}/join")
    as_("u1").post("/api/alliances/me/invite", json={"username": "user3"})
    pen = {"pct": 20.0, "blocked": True, "until": (NOW + dt.timedelta(days=3)).isoformat()}
    run(db.users.update_many({"id": {"$in": ["u2", "u3"]}}, {"$set": {"alliance_leave_penalty": pen}}))
    rid = as_("u1").get("/api/alliances/me").json()["requests"][0]["id"]
    assert code(as_("u1").post(f"/api/alliances/me/requests/{rid}/accept")) == "player_leave_block"
    inv = as_("u3").get("/api/alliances/me").json()["invites"][0]["id"]
    assert code(as_("u3").post(f"/api/alliances/invites/{inv}/accept")) == "leave_block"
    assert run(db.alliance_members.count_documents({})) == 1


def test_kick_and_disband_cost_nothing_and_admin_can_switch_off(world):  # noqa: F811
    db, as_, _, _ = world
    a = make(as_)
    for u in ("u2", "u3", "u4"):
        as_(u).post(f"/api/alliances/{a['id']}/join")
    as_("u1").post("/api/alliances/me/members/u2/kick")
    run(al.save_config(db, {"leave_penalty_step_pct": 0}))
    assert as_("u3").get("/api/alliances/me").json()["leave_next"] is None
    assert leave(as_, "u3") is None
    as_("u1").post("/api/alliances/me/disband")
    assert not any("alliance_leave_penalty" in user(db, u) for u in ("u1", "u2", "u3", "u4"))
    with pytest.raises(ValueError):
        run(al.save_config(db, {"leave_penalty_max_pct": 100}))


def test_admin_changes_do_not_break_running_penalties(world):  # noqa: F811
    db, as_, _, _ = world
    a = make(as_)
    until = (NOW + dt.timedelta(days=3)).isoformat()
    as_("u2").post(f"/api/alliances/{a['id']}/join")
    run(db.users.update_one({"id": "u2"}, {"$set": {"alliance_leave_penalty": {"pct": 15.0, "until": until}}}))
    run(db.users.update_one({"id": "u3"}, {"$set": {"alliance_leave_penalty": {"pct": 20.0, "until": until, "blocked": True}}}))
    run(al.save_config(db, {"leave_penalty_max_pct": 30}))
    assert code(as_("u3").post(f"/api/alliances/{a['id']}/join")) == "leave_block"           # promised for the whole week
    run(al.save_config(db, {"leave_penalty_max_pct": 10}))
    assert leave(as_) == {"pct": 15.0, "days": 7, "blocked": True}                           # never smaller after an exit
    run(al.save_config(db, {"leave_penalty_max_pct": 0}))                                    # off: everyone is released
    assert not any("alliance_leave_penalty" in user(db, u) for u in ("u2", "u3"))
    assert as_("u3").post(f"/api/alliances/{a['id']}/join").json()["status"] == "joined"


def test_two_exits_at_once_give_one_penalty(world):  # noqa: F811
    db, as_, _, _ = world
    a = make(as_)
    as_("u2").post(f"/api/alliances/{a['id']}/join")

    async def both():
        return await asyncio.gather(al.leave(db, "u2"), al.leave(db, "u2"), return_exceptions=True)
    asyncio.run(both())
    assert user(db)["alliance_leave_penalty"]["pct"] == 5
    assert run(db.alliances.find_one({"id": a["id"]}))["members_count"] == 1


# ── production ──
def pen(pct, days=3):
    return {"alliance_leave_penalty": {"pct": pct, "until": (NOW + dt.timedelta(days=days)).isoformat()}}


def fx(u, enforce=True):
    return p.effective_buffs(u, {"id": "b", "business_type": "helios", "level": 1}, {},
                             p.effect_configuration(enforce=enforce), NOW)


def test_output_falls_by_the_penalty_inputs_do_not():
    for pct in (5, 10, 15, 20):
        e = fx(pen(pct))
        out, cost, _ = p.modifiers(e, "s", "b", capped=True)
        assert out == 1 - Decimal(pct) / 100 and cost == 1
        assert p.summary(e, True)["stack"]["output"] == pytest.approx(1 - pct / 100)
    assert fx(pen(20, days=-1)).penalty == 1                                                 # over
    assert leave_penalty({"alliance_leave_penalty": {"pct": "x", "until": "y"}}) is None and leave_penalty_mult({}) == 1


def test_penalty_is_taken_after_the_cap():
    boosted = {"alliance_effects": {"production_multiplier": 2}, **pen(10)}
    assert p.modifiers(fx(boosted), "s", "b", capped=True)[0] == p.MAX_OUTPUT * Decimal("0.9")
    s = p.summary(fx(boosted), True)
    assert s["stack"]["output"] == pytest.approx(1.17) and "output" in s["limited"]


def test_the_real_tick_makes_less_on_every_business(monkeypatch):
    """Two players with the same businesses (level 0 included); the one who left an alliance gets 90 %."""
    import background_tasks as bt
    from tests.test_production_rework_tick import NOW as T, business, setup

    async def go(db):
        until = (T + dt.timedelta(days=1)).isoformat()
        await db.users.insert_many([{"id": "free", "resources": {"biomass": 40}},
                                    {"id": "left", "resources": {"biomass": 40}, "alliance_leave_penalty": {"pct": 10, "until": until}}])
        for u in ("free", "left"):
            await db.businesses.insert_many([business(f"{u}1", u), business(f"{u}2", u, level=3),
                                             business(f"{u}0", u, level=0, is_zero_business=True)])
        await bt.economic_tick(now=T)
        out = {b["id"]: sum((b.get("produced_total") or {}).values()) async for b in db.businesses.find({})}
        for n in "012":
            assert out[f"free{n}"] > 0
            assert out[f"left{n}"] == pytest.approx(out[f"free{n}"] * 0.9, abs=2e-6)
    setup(monkeypatch, go)
