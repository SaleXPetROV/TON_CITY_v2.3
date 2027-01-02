"""Is the server still quick? Every process counts its answers; once a minute the jobs process looks at the sums of
all processes and tells the admins (bell, Telegram) when something stays wrong:

    answers      more than 5% of the answers of the last minutes took longer than 0.5 s
    overload     requests were refused (core/overload.py)
    tick         production takes longer than 1 s several minutes in a row
    stopped      production has not finished for several minutes
    processor    the computer is more than 70% busy
    memory       less than 10% of the memory is free

A problem is told after it has lasted STEADY checks in a row, again not earlier than REMIND_S later, and once more when
it is over.
"""
import asyncio
import logging
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

logger = logging.getLogger(__name__)

SLOW_S, SLOW_SHARE = 0.5, 0.05
TICK_MS, TICK_STOPPED_S = 1000, 300
CPU_SHARE, MEMORY_FREE = 0.70, 0.10
MIN_ANSWERS = 100                  # fewer answers say nothing about the server
STEADY, REMIND_S = 3, 3 * 3600
FLUSH_S, WINDOW_S = 20, 180
COLLECTION, STATE = "server_load", {"type": "load_watch"}

_n = _slow = _refused = 0
_paths: Counter = Counter()
_tasks: list = []
_cpu_before: Optional[tuple] = None
_ID = re.compile(r"/(?=[^/]*\d)[^/]{6,}(?=/|$)")


# ── counting (every process) ──
def answered(method: str, path: str, seconds: float) -> None:
    global _n, _slow
    _n += 1
    if seconds > SLOW_S:
        _slow += 1
        if len(_paths) < 500:
            _paths[f"{method} {_ID.sub('/…', path)}"] += 1


def refused() -> None:
    global _refused
    _refused += 1


async def flush(db) -> None:
    global _n, _slow, _refused
    if not (_n or _refused):
        return
    row = {"at": datetime.now(timezone.utc), "n": _n, "slow": _slow, "refused": _refused,
           "paths": [[p, c] for p, c in _paths.most_common(5)]}
    _n = _slow = _refused = 0
    _paths.clear()
    await db[COLLECTION].insert_one(row)


async def _loop(db) -> None:
    indexed = False
    while True:
        await asyncio.sleep(FLUSH_S)
        try:
            if not indexed:
                await db[COLLECTION].create_index("at", expireAfterSeconds=3 * 86400)
                indexed = True
            await flush(db)
        except Exception as e:
            logger.warning("server load: %s", e)


def start(db) -> None:
    if not _tasks:
        _tasks.append(asyncio.create_task(_loop(db)))


def stop() -> None:
    while _tasks:
        _tasks.pop().cancel()


# ── looking (the jobs process, once a minute) ──
def _cpu_busy() -> Optional[float]:
    """Share of the processor time of the whole computer used since the last call."""
    global _cpu_before
    try:
        with open("/proc/stat") as f:
            ticks = [int(x) for x in f.readline().split()[1:9]]
    except (OSError, ValueError):                     # not Linux
        return None
    now = sum(ticks), ticks[3] + ticks[4]
    before, _cpu_before = _cpu_before, now
    if not before or now[0] <= before[0]:
        return None
    return 1 - (now[1] - before[1]) / (now[0] - before[0])


def _memory_free() -> Optional[float]:
    try:
        with open("/proc/meminfo") as f:
            rows = dict(line.split(":") for line in f)
        return int(rows["MemAvailable"].split()[0]) / int(rows["MemTotal"].split()[0])
    except (OSError, ValueError, KeyError):
        return None


async def problems(db) -> Dict[str, str]:
    now, out = datetime.now(timezone.utc), {}
    rows = await db[COLLECTION].find({"at": {"$gt": now - timedelta(seconds=WINDOW_S)}}).to_list(None)
    n, slow, no = (sum(r[k] for r in rows) for k in ("n", "slow", "refused"))
    if n >= MIN_ANSWERS and slow > n * SLOW_SHARE:
        paths = Counter()
        for r in rows:
            paths.update(dict(r["paths"]))
        out["answers"] = (f"Ответы дольше {SLOW_S} с: {slow} из {n} за последние {WINDOW_S // 60} мин "
                          f"({slow / n:.0%}). Чаще всего: " + "; ".join(f"{p} — {c}" for p, c in paths.most_common(3)))
    if no:
        out["overload"] = f"Сервер перегружен: {no} запросов отклонено за последние {WINDOW_S // 60} мин. " \
                          "Операции этих игроков не начинались, деньги не затронуты."
    runs = await db.production_runs.find({"status": "completed"}, {"duration_ms": 1, "completed_at": 1}).sort(
        "_id", -1).to_list(STEADY)
    times = [r.get("duration_ms") or 0 for r in runs]
    if len(times) == STEADY and min(times) > TICK_MS:
        out["tick"] = "Расчёт производства идёт дольше 1 с: " + ", ".join(f"{t / 1000:.1f} с" for t in times)
    if runs and now.timestamp() - (runs[0]["_id"] + 1) * 60 > TICK_STOPPED_S:
        out["stopped"] = "Производство не рассчитывалось уже " \
                         f"{int((now.timestamp() - runs[0]['_id'] * 60) // 60)} мин — проверьте фоновый процесс."
    cpu, free = _cpu_busy(), _memory_free()
    if cpu is not None and cpu > CPU_SHARE:
        out["processor"] = f"Процессор сервера занят на {cpu:.0%} (порог {CPU_SHARE:.0%})."
    if free is not None and free < MEMORY_FREE:
        out["memory"] = f"На сервере свободно только {free:.0%} памяти."
    return out


async def check(db, tell=None) -> Dict[str, str]:
    """Look and tell. Returns what was told."""
    if tell is None:
        from core.admin_notice import tell_admins as tell
    found, told = await problems(db), {}
    state = (await db.admin_settings.find_one(STATE) or {}).get("kinds") or {}
    now = time.time()
    for kind in {*found, *state}:
        s = state.get(kind) or {"row": 0, "told": 0, "open": False}
        if kind in found:
            s["row"] = max(0, s["row"]) + 1
            if s["row"] >= STEADY and now - s["told"] > REMIND_S:
                told[kind] = found[kind]
                s.update(told=now, open=True)
        else:
            s["row"] = min(0, s["row"]) - 1
            if s["open"] and s["row"] <= -STEADY:
                told[kind] = ""
                s.update(open=False, told=0)
        state[kind] = s
    state = {k: s for k, s in state.items() if s["open"] or s["row"] > -STEADY}
    await db.admin_settings.update_one(STATE, {"$set": {"kinds": state}}, upsert=True)
    bad = [t for t in told.values() if t]
    if bad:
        await tell(db, "Нагрузка на сервер", "\n\n".join(bad))
    over = [NAMES[k] for k, t in told.items() if not t]
    if over:
        await tell(db, "Нагрузка на сервер: снова в норме", "В норме: " + ", ".join(over) + ".")
    return told


NAMES = {"answers": "скорость ответов", "overload": "очередь запросов", "tick": "расчёт производства",
         "stopped": "фоновые задачи", "processor": "процессор", "memory": "память"}
