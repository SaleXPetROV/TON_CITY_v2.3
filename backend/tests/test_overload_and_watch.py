"""Speed, steps 5–7: the queue of an overloaded server, the watch over the load, long jobs, limits common to all processes."""
import asyncio
import importlib
from datetime import datetime, timedelta, timezone

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
from core import long_jobs, load_watch  # noqa: E402
from core.overload import Gate, OverloadMiddleware  # noqa: E402


def run(c):
    return asyncio.run(c)


def _db():
    return mongomock_motor.AsyncMongoMockClient()["watch"]


async def _call(app, method="GET", path="/api/x"):
    sent = []

    async def send(m):
        sent.append(m)
    await app({"type": "http", "method": method, "path": path, "headers": []}, None, send)
    return sent[0]["status"], sent[1]["body"]


class _App:
    """Counts what was really done; every request takes `t`."""
    def __init__(self, t=0.05):
        self.t, self.done, self.now, self.top = t, [], 0, 0

    async def __call__(self, scope, receive, send):
        self.now += 1
        self.top = max(self.top, self.now)
        await asyncio.sleep(self.t)
        self.now -= 1
        self.done.append(scope["method"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def test_overload_refuses_before_anything_is_done():
    async def go():
        app = _App()
        guard = OverloadMiddleware(app, Gate(active=5, waiting=10, wait_s=1))
        res = await asyncio.gather(*(_call(guard, "POST") for _ in range(40)))
        ok = [r for r in res if r[0] == 200]
        no = [r for r in res if r[0] == 503]
        assert len(ok) == len(app.done) == 15 and len(no) == 25          # every «yes» was done, no «no» was
        assert app.top == 5 and b"overloaded" in no[0][1]
        assert guard.gate.active == 0 and guard.gate.waiting() == 0
        assert (await _call(guard))[0] == 200                            # and it works again at once
    run(go())


def test_changes_go_before_reads_and_nobody_waits_for_ever():
    async def go():
        app = _App(0.1)
        guard = OverloadMiddleware(app, Gate(active=1, waiting=10, wait_s=0.35))
        tasks = [asyncio.create_task(_call(guard, m)) for m in ("GET", "GET", "GET", "GET", "GET", "POST")]
        res = [r[0] for r in await asyncio.gather(*tasks)]
        assert app.done[:2] == ["GET", "POST"] and res[5] == 200
        assert 503 in res and guard.gate.active == 0 and guard.gate.waiting() == 0
    run(go())


def test_a_player_who_left_the_queue_keeps_no_place():
    async def go():
        gate = Gate(active=1, waiting=10, wait_s=5)
        assert await gate.enter(True)
        gone = asyncio.create_task(gate.enter(True))
        await asyncio.sleep(0)
        gone.cancel()
        gate.leave()
        await asyncio.gather(gone, return_exceptions=True)
        assert gate.active == 0 and gate.waiting() == 0
        # the place is given and the player leaves at the same moment
        assert await gate.enter(True)
        gone = asyncio.create_task(gate.enter(True))
        await asyncio.sleep(0)
        gate.leave()
        gone.cancel()
        await asyncio.gather(gone, return_exceptions=True)
        assert gate.active == 0
    run(go())


def test_health_and_the_bot_never_wait():
    async def go():
        guard = OverloadMiddleware(_App(0), Gate(active=1, waiting=1, wait_s=0.05))
        assert await guard.gate.enter(True)
        assert (await _call(guard, path="/api/health"))[0] == 200
        assert (await _call(guard, "POST", "/api/telegram/webhook"))[0] == 200
        assert (await _call(guard))[0] == 503
    run(go())


def test_admins_are_told_once_and_when_it_is_over(monkeypatch):
    async def go():
        db, said = _db(), []

        async def tell(_db, title, text):
            said.append((title, text))
        monkeypatch.setattr(load_watch, "_cpu_busy", lambda: 0.1)
        monkeypatch.setattr(load_watch, "_memory_free", lambda: 0.5)
        minute = int(datetime.now(timezone.utc).timestamp()) // 60
        await db.production_runs.insert_many([{"_id": minute - i, "status": "completed", "duration_ms": 400} for i in range(5)])
        now = datetime.now(timezone.utc)
        await db.server_load.insert_one({"at": now, "n": 1000, "slow": 20, "refused": 0, "paths": []})
        for _ in range(4):
            await load_watch.check(db, tell)
        assert said == []                                                  # 2% slow answers: normal
        await db.server_load.insert_one({"at": now, "n": 1000, "slow": 300, "refused": 0, "paths": [["GET /api/x", 300]]})
        for _ in range(load_watch.STEADY - 1):
            await load_watch.check(db, tell)
        assert said == []                                                  # not yet steady
        for _ in range(5):
            await load_watch.check(db, tell)
        assert len(said) == 1 and "GET /api/x — 300" in said[0][1]         # told once
        await db.server_load.delete_many({})
        for _ in range(5):
            await load_watch.check(db, tell)
        assert len(said) == 2 and "норме" in said[1][0]
    run(go())


def test_slow_and_stopped_production_is_noticed(monkeypatch):
    async def go():
        db = _db()
        monkeypatch.setattr(load_watch, "_cpu_busy", lambda: 0.95)
        monkeypatch.setattr(load_watch, "_memory_free", lambda: 0.05)
        minute = int(datetime.now(timezone.utc).timestamp()) // 60
        await db.production_runs.insert_many([{"_id": minute - 20 - i, "status": "completed", "duration_ms": 1500} for i in range(3)])
        assert set(await load_watch.problems(db)) == {"tick", "stopped", "processor", "memory"}
        await db.production_runs.insert_one({"_id": minute - 1, "status": "completed", "duration_ms": 300})
        assert set(await load_watch.problems(db)) == {"processor", "memory"}
    run(go())


def test_ids_do_not_split_the_statistics():
    load_watch._paths.clear()
    for i in range(3):
        load_watch.answered("POST", f"/api/business/5f0c-{i}a2b3c4/start-shift", 0.9)
    assert dict(load_watch._paths) == {"POST /api/business/…/start-shift": 3}
    load_watch._n = load_watch._slow = 0
    load_watch._paths.clear()


def test_a_long_job_runs_once_and_is_not_repeated_after_a_crash(monkeypatch):
    async def go():
        db, did, lost = _db(), [], []

        async def work(_db, n):
            did.append(n)

        async def gone(_db, n):
            lost.append(n)
        monkeypatch.setitem(long_jobs._kinds, "t", (work, gone))
        monkeypatch.setattr(long_jobs.bus, "running", lambda: True)
        await long_jobs.start(db, "t", n=1)
        assert did == []                                                   # the site only leaves the task
        await asyncio.gather(long_jobs.take(db), long_jobs.take(db))
        await asyncio.gather(*long_jobs._running.values())
        assert did == [1] and (await db.long_jobs.find_one({}))["status"] == "done"
        await db.long_jobs.insert_one({"_id": "x", "kind": "t", "args": {"n": 2}, "status": "running",
                                       "alive_at": datetime.now(timezone.utc) - timedelta(minutes=5)})
        await long_jobs.take(db)
        assert did == [1] and lost == [2]
        assert (await db.long_jobs.find_one({"_id": "x"}))["status"] == "interrupted"
    run(go())


def test_limits_live_in_redis_only_when_it_is_configured(monkeypatch):
    import security_middleware as sm
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert "Memory" in type(sm._make_limiter()._storage).__name__
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")              # nobody answers there: the limits still work
    if importlib.util.find_spec("redis"):
        limiter = sm._make_limiter()
        assert "Redis" in type(limiter._storage).__name__ and limiter._in_memory_fallback_enabled


def test_waiting_for_a_partner_gives_the_place_to_others():
    from core.overload import outside
    later = []

    async def go():
        async def app(scope, receive, send):
            if scope["path"] == "/slow":
                async with outside():
                    await asyncio.sleep(.3)

                async def after():
                    await asyncio.sleep(.1)
                    async with outside():                        # the answer has been given: nothing to give back
                        later.append(guard.gate.active)
                asyncio.ensure_future(after())
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})
        guard = OverloadMiddleware(app, Gate(active=2, waiting=10, wait_s=.1))
        slow = [asyncio.ensure_future(_call(guard, path="/slow")) for _ in range(2)]
        await asyncio.sleep(.05)
        assert guard.gate.active == 0
        assert [r[0] for r in await asyncio.gather(*(_call(guard) for _ in range(8)))] == [200] * 8
        assert [r[0] for r in await asyncio.gather(*slow)] == [200, 200]
        await asyncio.sleep(.2)
        assert later == [0, 0] and guard.gate.active == 0
    run(go())


def test_workers_outlive_a_database_that_is_away_at_the_start(monkeypatch):
    from core import load_watch, long_jobs

    class Away:
        """The first index command fails."""
        def __init__(self, db):
            self.db, self.failed = db, 0

        def __getitem__(self, name):
            col = self.db[name]
            if not self.failed:
                async def create_index(*a, **k):
                    self.failed += 1
                    raise ConnectionError("no primary")
                return type("C", (), {"create_index": staticmethod(create_index)})()
            return col

    async def go():
        for module, pause in ((long_jobs, "LOOK_S"), (load_watch, "FLUSH_S")):
            monkeypatch.setattr(module, pause, .02)
            away = Away(_db())
            task = asyncio.ensure_future(module._work(away) if module is long_jobs else module._loop(away))
            await asyncio.sleep(.2)
            assert away.failed == 1 and not task.done()
            task.cancel()
    run(go())
