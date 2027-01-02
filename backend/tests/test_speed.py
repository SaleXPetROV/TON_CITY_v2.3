"""Speed, steps 2–5: what the processes tell each other, values common to all of them, one read of the player per
request, the map prepared once, finding an address, the launcher of several processes."""
import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")


def run(c):
    return asyncio.run(c)


def _db(name="speed"):
    return mongomock_motor.AsyncMongoMockClient()[name]


# ── values common to all processes ──
def test_codes_are_common_encrypted_and_used_once(monkeypatch):
    import core.shared_dict as sd

    async def go():
        db = _db()
        monkeypatch.setattr(sd, "_db", lambda: db)
        here, there = sd.SharedDict("codes", 60), sd.SharedDict("codes", 60)      # two processes
        await here.set("Ann@x.io", {"code": "123456"})
        assert "123456" not in str(await db[sd.COLLECTION].find_one({}))
        assert [(await there.attempt("Ann@x.io"))["attempts"] for _ in range(3)] == [1, 2, 3]
        assert (await here.get("Ann@x.io"))["attempts"] == 3                       # guesses are counted together
        assert await sd.SharedDict("other", 60).get("Ann@x.io") is None
        assert [await there.pop("Ann@x.io"), await here.pop("Ann@x.io")] == [True, False]
        await here.set("old", {"code": "1"}, ttl=-5)
        assert (await here.get("old"))["expired"] is True
    run(go())


def test_codes_by_email_cannot_be_guessed_or_asked_for_without_end(monkeypatch):
    import api.base
    import auth_handler as ah
    import core.shared_dict as sd
    from fastapi import HTTPException

    async def go():
        db = _db()
        monkeypatch.setattr(sd, "_db", lambda: db)
        monkeypatch.setattr(api.base, "db", db)
        assert sorted(await asyncio.gather(*(ah._reset_request_allowed("Ann@x.io") for _ in range(10)))) == [False] * 9 + [True]
        for _ in range(4):
            await ah._reset_gap.pop("ann@x.io")
            assert await ah._reset_request_allowed("ann@x.io")
        await ah._reset_gap.pop("ann@x.io")
        assert not await ah._reset_request_allowed("ann@x.io")                       # the sixth in an hour

        await db.users.insert_one({"id": "u1", "email": "ann@x.io"})
        me = {"id": "u1", "email": "ann@x.io"}

        async def verify(code):
            try:
                return (await ah.email_change_verify_old(ah.EmailChangeVerifyOldRequest(code=code), me))["status"]
            except HTTPException as e:
                return e.detail
        codes = {"old_code": "111111", "new_code": None, "new_email": None, "user_id": "u1"}
        await ah.email_change_codes.set("ann@x.io", codes)
        assert [await verify("111111") for _ in range(7)] == ["success"] * 7          # the right one is not a guess
        assert [await verify("222222") for _ in range(5)] == ["Неверный код"] * 5
        assert "попыток" in await verify("111111") and "не найден" in await verify("111111")

        done = ah.EmailChangeCompleteRequest(new_email="new@x.io", old_code="111111", new_code="None")
        await ah.email_change_codes.set("ann@x.io", codes)                            # no code was sent to the new address
        with pytest.raises(HTTPException):
            await ah.email_change_complete(done, me)
        assert (await db.users.find_one({}))["email"] == "ann@x.io"
    run(go())


def test_a_new_bot_token_and_wiki_sections_reach_every_process(monkeypatch):
    import core.database
    import os
    import routes.wiki as wiki
    import telegram_bot
    import wiki_gitbook
    from core import bot_token, bus, ref_links                                       # noqa: F401
    from routes.telegram_login_link import _get_bot_username

    async def go():
        db = _db()
        monkeypatch.setattr(core.database, "db", db)
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:old")
        monkeypatch.setattr(telegram_bot, "telegram_bot", telegram_bot.TelegramBot(db))
        telegram_bot.telegram_bot._token_cache, telegram_bot.telegram_bot._token_cache_ts = "1:old", time.monotonic()
        _get_bot_username._cache = "old_bot"
        await db.game_settings.insert_one({"type": "telegram_settings", "bot_token": "2:new"})
        sections = [{"id": "zzz", "icon": "x", "t": {"ru": "Новый"}}]
        monkeypatch.setattr(wiki, "_GB_SECTIONS", [])
        monkeypatch.setattr(wiki_gitbook, "state", lambda _db: asyncio.sleep(0, {"sections": sections}))
        await bus._deliver(json.dumps([["bot.changed", None], ["wiki.synced", None]]))
        await asyncio.sleep(.05)
        assert os.environ["TELEGRAM_BOT_TOKEN"] == "2:new" and _get_bot_username._cache is None
        assert await telegram_bot.telegram_bot.get_bot_token() == "2:new"
        assert wiki._sections()[0]["id"] == "zzz"
    run(go())


def test_a_revoked_token_and_the_admin_code_cannot_be_hidden_behind_the_other_token(monkeypatch):
    """The handlers take the cookie before the header: the guards must look at the same token."""
    import api.http_guards as guards
    import jwt
    from auth_cookie import extract_token
    from core import token_revocation
    from fastapi import FastAPI, Request
    from httpx import ASGITransport, AsyncClient

    async def go():
        db = _db()
        monkeypatch.setattr(guards, "db", db)
        token_revocation._cache.clear()
        now = time.time()
        await db.users.insert_many([
            {"id": "a1", "is_admin": True, "is_2fa_enabled": True, "two_factor_secret": "x", "tokens_valid_after": now - 50},
            {"id": "u2"}])
        make = lambda sub, iat: jwt.encode({"sub": sub, "iat": iat, "exp": now + 99}, guards.SECRET_KEY, guards.ALGORITHM)  # noqa: E731
        old, new, other = make("a1", now - 90), make("a1", now - 10), make("u2", now - 10)
        app = FastAPI()
        app.add_middleware(guards.Admin2FAGateMiddleware)
        app.add_middleware(guards.SessionGuardMiddleware)

        @app.api_route("/api/me", methods=["GET"])
        @app.api_route("/api/admin/thing", methods=["POST"])
        async def who(request: Request):
            token = extract_token(request)
            return {"who": token and jwt.decode(token, guards.SECRET_KEY, algorithms=[guards.ALGORITHM])["sub"]}

        async def ask(cookie=None, bearer=None, method="GET", path="/api/me", name="access_token"):
            headers = {**({"cookie": f"a=1; {name}={cookie}; b=2"} if cookie else {}),
                       **({"authorization": f"Bearer {bearer}"} if bearer else {})}
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.request(method, path, headers=headers)
            return r.status_code, r.json().get("who"), "access_token=" in str(r.headers.get("set-cookie"))
        assert await ask(new) == await ask(None, new) == await ask(new, "junk") == (200, "a1", False)
        assert await ask(old) == await ask(None, old) == await ask(old, "junk") == (401, None, True)     # and the cookie goes
        for name in ("access_token", "access_token "):                          # somebody else's old cookie counts for nothing
            assert await ask(old, other, name=name) == (200, "u2", False)
        for bearer in (None, "junk", other):                                     # an admin with 2FA is asked for the code
            assert (await ask(new, bearer, "POST", "/api/admin/thing"))[0] == 401
    run(go())


def test_the_admin_log_names_an_admin_signed_in_by_cookie(monkeypatch):
    import api.http_guards as guards
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    import jwt

    async def go():
        db = _db()
        monkeypatch.setattr(guards, "db", db)
        await db.users.insert_one({"id": "a1", "email": "boss@x.io", "is_admin": True})
        app = FastAPI()
        app.add_middleware(guards.AdminAuditLogMiddleware)
        app.post("/api/admin/thing")(lambda: {"ok": 1})
        token = jwt.encode({"sub": "boss@x.io", "exp": int(time.time()) + 99}, guards.SECRET_KEY, guards.ALGORITHM)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t", cookies={"access_token": token}) as c:
            assert (await c.post("/api/admin/thing")).status_code == 200
        await asyncio.sleep(.1)
        names = await db.admin_audit_log.find({}).to_list(9)
        assert [d["admin_id"] for d in names] == ["a1"]
    run(go())


def test_a_change_reaches_the_memory_of_every_process():
    """`publish` of another process = `_deliver` here."""
    import founder_pass
    import quests
    from core import bus, token_revocation, ttl_cache

    async def go():
        ttl_cache._store["cfg:x"] = (time.monotonic() + 99, 1, None)
        founder_pass._perk_cache["u1"] = (time.monotonic(), {"a": 1})
        token_revocation._cache["u1"] = (time.monotonic() + 99, 0.0)
        quests._tpl_cache["items"] = [1]
        await bus._deliver(json.dumps([["cache.forget", "cfg:"], ["perks.changed", "u1"], ["tokens.revoked", ["u1"]],
                                       ["quests.templates", None], ["nobody.listens", 1]]))
        assert "cfg:x" not in ttl_cache._store and "u1" not in founder_pass._perk_cache
        assert "u1" not in token_revocation._cache and quests._tpl_cache["items"] == []
    run(go())


def test_bus_between_two_processes():
    """A real second process: what it publishes arrives here, and not back to itself."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    url = os.environ.get("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("needs GRAM_TEST_MONGO")
    code = ("import asyncio,sys\nfrom core import bus,mongo\n"
            "async def go():\n db=mongo.client()['test_gram_bus']\n await bus.start(db)\n"
            " for i in range(40):\n  bus.publish('t', i)\n  await asyncio.sleep(.1)\nasyncio.run(go())\n")

    async def go():
        from core import bus, mongo
        from motor.motor_asyncio import AsyncIOMotorClient
        got, own = [], []
        bus.subscribe("t", got.append)
        os.environ["MONGO_URL"], old = url, os.environ.get("MONGO_URL")
        mongo._client = None
        other = subprocess.Popen([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                                 env={**os.environ, "MONGO_URL": url})
        try:
            await bus.start(mongo.client()["test_gram_bus"])
            for _ in range(200):
                await asyncio.sleep(.1)
                if 39 in got:
                    break
            assert got and got == list(range(got[0], 40)), got                     # in order, none twice
            bus.subscribe("mine", own.append)
            bus.publish("mine", 1)
            await asyncio.sleep(.5)
            assert own == []
        finally:
            other.kill()
            other.wait()
            await bus.stop()
            bus._handlers.pop("t", None)
            bus._handlers.pop("mine", None)
            await mongo.client().close()
            mongo._client = None
            os.environ["MONGO_URL"] = old or url
            c = AsyncIOMotorClient(url)
            await c.drop_database("test_gram_bus")
            c.close()
    run(go())


def test_support_presence_is_known_everywhere_and_forgotten(monkeypatch):
    from support_handler import SupportWSManager

    async def go():
        m = SupportWSManager()
        m._presence_of_other(["p2", ["u1"], ["agent7"]])
        assert m.is_user_online("u1") and m.online_agents() == {"agent7"}
        when, *who = m._others["p2"]
        m._others["p2"] = (when - 3 * m.PRESENCE_S - 1, *who)                      # that process is silent: it died
        assert not m.is_user_online("u1") and m.online_agents() == set()
        said = []
        monkeypatch.setattr(m, "tell_presence", lambda: said.append(1))
        m.repeat_presence()
        assert not said
        m.user_conns["u2"] = {object()}
        m.repeat_presence()
        assert said
    run(go())


# ── one read of the player per request ──
def test_the_player_is_read_once_while_showing_and_always_while_changing():
    from core import signed_in
    from core.auth_tokens import find_user_by_sub
    from core.helpers import get_user_identifiers, resolve_owner_keys
    from core.token_revocation import is_revoked
    from types import SimpleNamespace

    async def request(db, method):
        signed_in.begin(method)
        assert not await is_revoked(db, {"sub": "a@x.io", "iat": time.time()})
        await db.users.update_one({"id": "u1"}, {"$set": {"balance_ton": 7}})      # somebody changes it meanwhile
        user = await find_user_by_sub(db, "a@x.io")
        me = SimpleNamespace(id="u1", wallet_address=None)
        first, second = await get_user_identifiers(db, me), await get_user_identifiers(db, me)
        keys = await resolve_owner_keys(db, "u1")
        return user["balance_ton"], first["user"]["balance_ton"], second["user"]["balance_ton"], set(keys)

    async def go():
        from core import token_revocation
        for method, expect in (("GET", (1, 1, 7)), ("POST", (1, 7, 7))):
            token_revocation._cache.clear()
            db = _db()
            await db.users.insert_one({"id": "u1", "email": "a@x.io", "username": "ann", "balance_ton": 1})
            *money, keys = await asyncio.create_task(request(db, method))
            assert tuple(money) == expect, method
            assert keys == {"u1", "a@x.io", "ann"}
    run(go())


def test_an_ambiguous_subject_is_still_refused_and_revocation_sees_all_accounts():
    from core import signed_in, token_revocation
    from core.auth_tokens import find_user_by_sub

    async def go():
        token_revocation._cache.clear()
        db = _db()
        await db.users.insert_many([{"id": "u1", "email": "a@x.io"}, {"id": "u2", "username": "a@x.io", "tokens_valid_after": 500.0}])
        signed_in.begin("GET")
        assert await token_revocation.is_revoked(db, {"sub": "a@x.io", "iat": 100})
        assert await find_user_by_sub(db, "a@x.io") is None
        assert signed_in.look(db, "u1") is None
    run(go())


def test_an_old_record_is_not_found_by_a_background_task(monkeypatch):
    from core import signed_in

    async def go():
        db = _db()
        signed_in.begin("GET")
        signed_in.is_player(db, {"id": "u1"})
        assert signed_in.look(db, "u1") and signed_in.look(_db(), "u1") is None and signed_in.look(db, "u2") is None
        real = time.monotonic
        monkeypatch.setattr(signed_in.time, "monotonic", lambda: real() + signed_in.KEEP_S + 1)
        assert signed_in.look(db, "u1") is None and signed_in.take(db, "u1") is None
    run(go())


# ── the map ──
def _island(monkeypatch, lots=3):
    from core import map_snapshot as ms
    state = {"builds": 0, "lots": {f"{i},0": {"x": i, "y": 0, "owner": None} for i in range(lots)}, "name": "map"}

    async def read_map(db):
        state["builds"] += 1
        await asyncio.sleep(.01)
        cells = [dict(c) for c in state["lots"].values()]
        return {"id": state["name"], "cells": cells, "stats": {"owned": sum(1 for c in cells if c["owner"])}}
    monkeypatch.setattr(ms, "read_map", read_map)
    return ms, state


def test_the_map_is_built_once_for_everybody_and_changes_are_small(monkeypatch):
    ms, state = _island(monkeypatch)

    async def go():
        m = ms.MapSnapshot(None)
        snaps = await asyncio.gather(*(m.get() for _ in range(50)))
        assert state["builds"] == 1 and len({s.version for s in snaps}) == 1
        old = snaps[0]
        assert json.loads(m.changes(old, old.version))["cells"] == []
        state["lots"]["1,0"]["owner"] = "ann"
        assert (await m.get()).version == old.version                              # still young enough for others …
        mine = await m.get(fresh=True)                                             # … but the buyer sees the purchase
        delta = json.loads(m.changes(mine, old.version))
        assert [c["x"] for c in delta["cells"]] == [1] and delta["stats"] == {"owned": 1}
        whole = json.loads(mine.body)
        assert whole["snapshot"] == mine.version and len(whole["cells"]) == 3
        assert m.changes(mine, "unknown") is None
        state["name"] = "another map"
        assert m.changes(await m.get(fresh=True), mine.version) is None            # another layout: the whole map
    run(go())


def test_both_processes_call_the_same_map_by_the_same_name(monkeypatch):
    ms, _ = _island(monkeypatch)

    async def go():
        assert (await ms.MapSnapshot(None).get()).version == (await ms.MapSnapshot(None).get()).version
    run(go())


def test_a_page_may_go_on_with_another_process(monkeypatch):
    ms, state = _island(monkeypatch)
    said = []
    monkeypatch.setattr(ms.bus, "publish", lambda topic, data: said.append(json.loads(json.dumps([topic, data]))))

    async def go():
        here, there = ms.MapSnapshot(None), ms.MapSnapshot(None)
        await asyncio.gather(here.get(), there.get())
        state["lots"]["1,0"]["owner"] = "ann"
        page = await here.get(fresh=True)                                          # the page got this version here …
        state["lots"]["2,0"]["owner"] = "bob"
        newer = await there.get(fresh=True)
        assert there.changes(newer, page.version) is None
        there._told(said[0][1])
        newer.asked.clear()
        delta = json.loads(there.changes(newer, page.version))                     # … and goes on there
        assert said[0][0] == "map.version" and [c["owner"] for c in delta["cells"]] == ["bob"]
    run(go())


# ── small things ──
def test_seen_is_bounded_and_expires(monkeypatch):
    from core import seen
    s = seen.Seen(3)
    for i in range(10):
        s.add(i)
    assert 9 in s and sum(i in s for i in range(10)) <= 3
    s.discard(9)
    assert 9 not in s
    t = seen.Seen(3, ttl=5)
    t.add("a")
    real = time.monotonic
    monkeypatch.setattr(seen.time, "monotonic", lambda: real() + 6)
    assert "a" not in t


def test_owners_of_a_list_with_one_query():
    from core.helpers import find_owners

    async def go():
        db = _db()
        await db.users.insert_many([{"id": "u1", "wallet_address": "W1", "level": 1}, {"id": "u2", "username": "u1", "level": 2},
                                    {"id": "u3", "email": "c@x.io", "level": 3}])
        got = await find_owners(db, ["u1", "W1", "c@x.io", None, "nobody"], {"level": 1})
        assert {k: v["level"] for k, v in got.items()} == {"u1": 1, "W1": 1, "c@x.io": 3}
        assert await find_owners(db, [None, ""], {}) == {}
    run(go())


def test_ready_json_is_the_same_text_fastapi_makes():
    from fastapi.encoders import jsonable_encoder
    from core.fast_json import ready
    from decimal import Decimal
    data = {"a": [1, 2.5, None, True], "t": datetime(2027, 1, 1, 5, 6, 7, 89, timezone.utc), "s": {"x"}, "d": Decimal("1.5"),
            5: "five", "ы": "текст"}
    assert json.loads(ready(data).body) == json.loads(json.dumps(jsonable_encoder(data)))


def test_every_address_is_found_as_before():
    """The index asks fewer routers, and the first one that answers is the same."""
    import re
    from fastapi.routing import iter_route_contexts
    from starlette.routing import Match
    from server import app
    index = app.router.middleware_stack
    assert type(index).__name__ == "RouteIndex"

    def first(routes, method, path):
        partial = None
        for r in routes:
            match, _ = r.matches({"type": "http", "method": method, "path": path, "root_path": "", "headers": [], "app": app})
            if match == Match.FULL:
                return id(r)
            partial = partial or (match == Match.PARTIAL and -id(r)) or None
        return partial
    contexts, n, asked = list(iter_route_contexts(app.router.routes)), 0, []
    for context in contexts[::4]:
        path = re.sub(r"{[^}]+}", "x1", context.path)
        for p in (path, path + "/", path + "/more"):
            method = next(iter(context.methods or ("GET",)))
            few = index.candidates(p)
            assert first(few, method, p) == first(app.router.routes, method, p), (method, p)
            asked.append(len(few))
            n += 1
    assert n > 500 and sum(asked) / n < len(contexts) / 10
    from fastapi.testclient import TestClient
    client = TestClient(app)
    assert client.get("/api/no-such-page").status_code == 404
    assert client.delete("/api/health").status_code == 405


def test_rating_counts_all_players_not_the_first_thousand():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core import ttl_cache
    from routes.leaderboard import create_leaderboard_router
    ttl_cache._store.clear()
    db = _db()
    run(db.users.insert_many([{"id": f"u{i}", "balance_ton": i, "avatar": "pic"} for i in range(1500)]))
    app = FastAPI()
    app.include_router(create_leaderboard_router(db))
    r = TestClient(app).get("/api/leaderboard?limit=2&me_id=u0").json()
    assert [(p["id"], p["rank"], p["avatar"]) for p in r["players"]] == [("u1499", 1, "pic"), ("u1498", 2, "pic")]
    assert r["me"]["rank"] == 1500 and r["total"] == 1500


def test_how_many_processes():
    import run_site
    assert run_site.how_many("3") == 3
    assert 1 <= run_site.how_many("auto") <= 4 and run_site.how_many("") == run_site.how_many("auto")


def test_the_old_start_command_still_works():
    """Servers are started with `uvicorn main:app` too (supervisor); without `app` there the site does not start."""
    import main
    import server
    assert main.app is server.app


# ── the jobs process ──
def test_only_one_process_of_the_site_starts_the_jobs(monkeypatch):
    import jobs

    async def go():
        db = _db()
        assert not await jobs._somebody_works(db)
        await db.scheduler_locks.insert_one({"_id": "scheduler_leader", "owner": "h:1:x",
                                             "expires_at": datetime.now(timezone.utc) + timedelta(seconds=30)})
        assert await jobs._somebody_works(db)
        assert await jobs._my_turn(db) and await jobs._my_turn(db)
        monkeypatch.setattr(jobs.os, "getpid", lambda: 999999)
        assert not await jobs._my_turn(db)
        await db.scheduler_locks.update_one({"_id": "jobs_supervisor"}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
        assert await jobs._my_turn(db)                                             # that process is gone
    run(go())


def test_the_support_card_of_a_player_without_wallet_shows_only_this_player(monkeypatch):
    import support_handler

    async def go():
        db = _db()
        monkeypatch.setattr(support_handler, "db", db)
        await db.users.insert_one({"id": "u1", "username": "ann"})
        await db.transactions.insert_many([{"id": "t1", "user_id": "u1"}, {"id": "t2", "user_id": "u2"}])
        await db.businesses.insert_many([{"id": "b1", "owner": "u1"}, {"id": "b2", "owner": "u2"}])
        card = await support_handler.agent_get_user_info("u1", agent={"id": "agent"})
        assert [t["id"] for t in card["transactions"]] == ["t1"] and [b["id"] for b in card["businesses"]] == ["b1"]
    run(go())


def test_a_ready_report_is_given_at_once_and_counted_again_behind_the_scenes(monkeypatch):
    from core import ttl_cache

    async def go():
        ttl_cache._ready.clear()
        n, owner = [0], object()

        async def count():
            n[0] += 1
            await asyncio.sleep(.01)
            return n[0]
        ask = lambda fresh=60, o=owner: ttl_cache.ready("t:x", fresh, count, owner=o)  # noqa: E731
        assert await asyncio.gather(*(ask() for _ in range(20))) == [1] * 20          # one count for all
        assert await ask(0) == 1                                                       # took .01 s: kept for 20 × that
        await asyncio.sleep(.3)
        assert [await ask(0), await ask(0)] == [1, 1]                                  # the old one, at once …
        await asyncio.sleep(.05)
        assert n == [2] and await ask(60) == 2                                         # … and one new count
        ttl_cache.invalidate("t:")
        assert await ask() == 3
        assert await ask(60, object()) == 4                                            # another database
        real = time.monotonic
        monkeypatch.setattr(ttl_cache.time, "monotonic", lambda: real() + ttl_cache.READY_KEEP_S + 1)
        assert await ask(60, owner) == 5                                               # too old to show
    run(go())


def test_what_is_forgotten_and_what_is_not_kept(monkeypatch):
    from core import ttl_cache

    async def go():
        for d in (ttl_cache._store, ttl_cache._ready, ttl_cache._void):
            d.clear()
        gate, n = asyncio.Event(), [0]

        async def count():
            n[0] += 1
            await gate.wait()
            return n[0]
        a, b = (asyncio.ensure_future(ttl_cache.ready(k, 60, count)) for k in ("one:x", "two:x"))
        await asyncio.sleep(.01)
        ttl_cache.invalidate("one:")                                                  # while both are being counted
        gate.set()
        await asyncio.gather(a, b)
        assert list(ttl_cache._ready) == ["two:x"] and not ttl_cache._store
        real = time.monotonic
        monkeypatch.setattr(ttl_cache.time, "monotonic", lambda: real() + 301)
        assert await ttl_cache.ready("two:x", 60, count) == 3                         # five minutes old: counted first
    run(go())


def test_the_first_fifty_are_said_to_the_database_too():
    import os
    url = os.environ.get("GRAM_TEST_MONGO")
    if not url:
        pytest.skip("needs GRAM_TEST_MONGO")
    from core import mongo

    async def go():
        client = mongo.connect(url)
        t = client["test_gram_limit"]["t"]
        try:
            await t.insert_many([{"n": i} for i in range(500)])
            for length, limit in ((300, 0), (300, 200), (200, 300), (None, 0), (0, 0)):
                cursor = t.find({}, {"_id": 0}).sort("n", 1).limit(limit)
                rows = await cursor.to_list(length)
                expect = min(length if length is not None else 500, limit or 500)
                assert [r["n"] for r in rows] == list(range(expect))
                assert length == 0 or not cursor.cursor_id or cursor._killed, (length, limit)     # nothing left open
            cursor = t.find({}, {"_id": 0}).sort("n", 1)
            assert (await cursor.__anext__())["n"] == 0 and (await cursor.to_list(5))[0]["n"] == 1
        finally:
            await client.drop_database("test_gram_limit")
            await client.close()
    run(go())


def test_the_same_token_is_checked_once_in_a_request_and_never_outlives_its_time(monkeypatch):
    import jwt
    from core import auth_tokens
    calls = []
    real, now = jwt.decode, time.time()
    monkeypatch.setattr(auth_tokens.jwt, "decode", lambda *a, **k: calls.append(1) or real(*a, **k))
    key = "k" * 40
    good = jwt.encode({"sub": "ann", "exp": int(now) + 60}, key, algorithm="HS256")
    other = jwt.encode({"sub": "bob", "exp": int(now) + 60}, key, algorithm="HS256")

    async def request():
        first = auth_tokens.decode(good, key)
        first["sub"] = "changed by the caller"
        assert auth_tokens.decode_access_token(good, key)["sub"] == "ann" and len(calls) == 1
        assert auth_tokens.decode(other, key)["sub"] == "bob" and len(calls) == 2
        with pytest.raises(jwt.InvalidTokenError):
            auth_tokens.decode(other, "another key" * 4)
        with pytest.raises(jwt.InvalidTokenError):
            auth_tokens.decode(other[:-3] + "abc", key)
        auth_tokens.decode(good, key)
        monkeypatch.setattr(auth_tokens.time, "time", lambda: now + 3600)
        before = len(calls)
        auth_tokens.decode(good, key)                            # too long ago: checked again
        assert len(calls) == before + 1
        purpose = jwt.encode({"sub": "ann", "typ": "biometry"}, key, algorithm="HS256")
        auth_tokens.decode(purpose, key)
        with pytest.raises(jwt.InvalidTokenError):
            auth_tokens.decode_access_token(purpose, key)        # still not a login token
    run(request())


def test_purchases_side_by_side_do_not_wait_for_the_treasury_and_every_tax_is_counted_once():
    from core import atomic, treasury
    from tests.tz.tzkit import rs

    async def go(db):
        await db.treasury_parts.insert_one({"add": {"total_tax": 1.0}})               # left by a process that died
        tries = [0]

        async def purchase(i):
            async def work(store):
                tries[0] += 1
                await store.users.insert_one({"id": f"u{i}"})
                await treasury.add(store, {"total_tax": 0.5, "count": 1})
                await asyncio.sleep(.02)                                               # both are open at the same time
                if i % 5 == 0:
                    raise RuntimeError("no money")
            try:
                await atomic.run(db, work)
            except RuntimeError:
                pass
        await db.users.create_index("id")
        await asyncio.gather(*(purchase(i) for i in range(20)))
        await treasury.fold(db)
        total = await db.admin_stats.find_one({"type": "treasury"})
        assert total["total_tax"] == 1 + 16 * 0.5 and total["count"] == 16
        assert await db.treasury_parts.count_documents({}) == 0 and await db.users.count_documents({}) == 16
        assert tries[0] == 20                                                          # nobody had to begin again
        await treasury.add(db, {"total_tax": 1})                                       # outside of a transaction: at once
        assert (await db.admin_stats.find_one({"type": "treasury"}))["total_tax"] == 10
    rs(go)
