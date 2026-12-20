"""Puts the answer base that comes with the code into db.willy_answers.

• the hand-written answers (willy/answers_ru.py);
• answers built from the game config, so they always match the code: every business (what it makes, what it uses,
  what its upgrade needs), every resource (who makes it, who needs it), every buff of a tier-3 resource, every
  booster and every patron buff.
An answer edited in the admin (origin "admin") is never overwritten; a seed answer is refreshed when SEED_REV grows."""
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

SEED_REV = 11


def _ru_list(xs: List[str]) -> str:
    xs = [x for x in xs if x]
    if not xs:
        return "—"
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " и " + xs[-1]


def generated() -> List[Dict[str, Any]]:
    from business_config import BUSINESSES, RESOURCE_TYPES, UPGRADE_COSTS_TABLE
    from wiki_content.effects import RES, T3, BOOST, PATRON
    try:
        from routes.buffs import RESOURCE_BUFFS
    except Exception:
        RESOURCE_BUFFS = {}
    try:
        from business_config import TIER3_BUFFS
    except Exception:
        TIER3_BUFFS = {}

    def rn(r):
        return (RES.get(r) or {}).get("ru") or (RESOURCE_TYPES.get(r) or {}).get("name_ru") or r

    def bn(code):
        from wiki_content.effects import BIZ
        n = BIZ.get(code) or (BUSINESSES.get(code) or {}).get("name") or {}
        return n.get("ru") or n.get("en") or code

    out: List[Dict[str, Any]] = []
    # businesses
    for code, b in BUSINESSES.items():
        from wiki_content.effects import BIZ
        name = bn(code)
        en = (BIZ.get(code) or {}).get("en") or (b.get("name") or {}).get("en") or ""
        old = (b.get("name") or {}).get("ru") or ""
        prod = rn(b.get("produces"))
        cons = [f"{rn(r)} ({str(v).replace('.', ',')} в сутки)" for r, v in (b.get("consumes") or {}).items()]
        from business_config import upgrade_spans, levels_label
        up = ", ".join(f"«{rn(r)}» (ур. {levels_label(a, z)})" for r, a, z in upgrade_spans(code))
        text = (f"{b.get('icon', '🏭')} {name} — бизнес эшелона {b.get('tier')}. Производит: {prod}. "
                + (f"Расход на первом уровне — {_ru_list(cons)}. " if cons else "Сырьё не нужно. ")
                + (f"Для улучшения нужен ещё ресурс: {up}." if up else ""))
        q = [f"что производит {name}", f"что делает {name}", f"{name}", f"что тратит {name}", f"сырье для {name}",
             f"что нужно для улучшения {name}", f"какой ресурс нужен для апгрейда {name}", f"{name} что дает",
             f"стоит ли покупать {name}", f"чем полезен {name}"]
        if en:
            q += [en, f"what does {en} produce"]
        if old and old != name:
            q += [old, f"что производит {old}"]
        out.append({"key": f"biz:{code}", "topic": "business", "title": f"{name}: что производит и что тратит",
                    "wiki": "chains", "text": text.strip(), "phrasings": q, "checks": [], "route": None})
    # resources
    for r, info in RESOURCE_TYPES.items():
        name = rn(r)
        makers = [bn(c) for c, b in BUSINESSES.items() if b.get("produces") == r]
        users = [bn(c) for c, b in BUSINESSES.items() if r in (b.get("consumes") or {})]
        from business_config import upgrade_spans, levels_label
        ups = [f"{bn(c)} (ур. {levels_label(a, z)})" for c in UPGRADE_COSTS_TABLE
               for res, a, z in upgrade_spans(c) if res == r]
        tier = info.get("tier")
        text = f"«{name}» — ресурс эшелона {tier}. Производит: {_ru_list(makers)}. Купить можно в Торговле → «Купить». "
        if users:
            text += f"Сырьё для: {_ru_list(users)}. "
        if ups:
            text += f"Нужен для улучшения бизнесов: {_ru_list(ups)}. "
        if r in T3:
            text += f"Можно включить как баф: {T3[r]['ru']}."
        q = [f"где взять {name}", f"где купить {name}", f"кто производит {name}", f"для чего нужен {name}", f"зачем {name}",
             f"что такое {name}", f"{name}", f"откуда брать {name}", f"{name} где достать"]
        out.append({"key": f"res:{r}", "topic": "warehouse", "title": f"{name}: где взять и для чего", "wiki": "resources",
                    "text": text.strip(), "phrasings": q, "checks": [], "route": None})
    # buffs of tier-3 resources
    for r, d in T3.items():
        name, bb = rn(r), RESOURCE_BUFFS.get(r) or {}
        text = (f"{bb.get('icon', '🔮')} {name} как баф: {d['ru']}, {bb.get('duration_days', 7)} дн. на все ваши бизнесы. "
                f"Склад → Усилители → «Активировать» (тратится 1 шт.). Не включается сам. Сейчас включено: {{buffs_active}}.")
        q = [f"что дает {name}", f"баф {name}", f"какой баф у {name}", f"что будет если активировать {name}",
             f"зачем активировать {name}", f"эффект {name}", f"{name} баф сколько дней", f"как работает {name}",
             f"как использовать {name}", f"{name} активировать", f"как включить {name}", f"как активировать {name}",
             f"куда применить {name}", f"бустануть бизнес {name}"]
        out.append({"key": f"t3:{r}", "topic": "warehouse", "title": f"Баф: {name}", "wiki": "t3-buffs", "text": text,
                    "phrasings": q, "checks": [], "route": "/resources"})
    icons = {"auto_shift": "🔁", "warehouse_guard": "🛡", "repair_all": "🔧", "xp_x2": "✨", "streak_shield": "🔰"}
    for k, x in BOOST.items():
        name = x["n"]["ru"]
        text = f"{icons.get(k, '⚡')} {name}: {x['d']['ru']} Включается в Склад → Усилители. Продать нельзя."
        q = [f"что дает {name}", f"{name}", f"усилитель {name}", f"как работает {name}", f"зачем {name}",
             f"как включить {name}", f"{name} что это"]
        out.append({"key": f"boost:{k}", "topic": "warehouse", "title": f"Усилитель: {name}", "wiki": "boosters",
                    "text": text, "phrasings": q, "checks": [], "route": "/resources"})
    for k, x in PATRON.items():
        name = x["n"]["ru"]
        icon = (TIER3_BUFFS.get(k) or {}).get("icon", "✨")
        text = (f"{icon} «{name}» — баф покровителя: {x['d']['ru']} Его выбирает владелец бизнеса-покровителя "
                f"(эшелон 3) для своих подопечных.")
        q = [f"что дает {name}", f"баф {name}", f"{name}", f"что такое {name}", f"{name} покровитель"]
        out.append({"key": f"patron:{k}", "topic": "business", "title": f"Баф покровителя: {name}", "wiki": "patron-buffs",
                    "text": text, "phrasings": q, "checks": [], "route": None})
    return out


def all_seed() -> List[Dict[str, Any]]:
    from .answers_ru import H
    from .answers_gen import all_generated
    return list(H) + generated() + all_generated()


def _hash(a: Dict[str, Any]) -> str:
    import hashlib
    import json
    return hashlib.sha1(json.dumps(a, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


async def seed(db) -> int:
    """New answers are inserted; a seed answer (not edited in the admin) is refreshed only when its text changed
    (seed_hash). A refresh replaces the document (delete + insert in batches of 200, keeping its id, stats and switches):
    thousands of in-place updates in one go stalled the local FerretDB."""
    from . import index as _index
    now = datetime.now(timezone.utc).isoformat()
    keep = {"_id": 0, "key": 1, "origin": 1, "seed_rev": 1, "seed_hash": 1, "id": 1, "enabled": 1, "status": 1,
            "created_at": 1, "stats": 1}
    cur = {d["key"]: d async for d in db.willy_answers.find({"key": {"$ne": None}}, keep)}
    new, upd = [], []
    for a in all_seed():
        h = _hash(a)
        doc = {**a, "origin": "seed", "seed_rev": SEED_REV, "seed_hash": h, "updated_at": now}
        doc.setdefault("handoff", False)
        doc.setdefault("agent_only", False)
        c = cur.get(a["key"])
        if not c:
            doc.update(id=str(uuid.uuid4()), enabled=True, status="ok", created_at=now,
                       stats={"shown": 0, "helped": 0, "not_helped": 0})
            new.append(doc)
        elif c.get("origin") == "seed" and c.get("seed_hash") != h:
            doc.update(id=c.get("id") or str(uuid.uuid4()), enabled=c.get("enabled", True), status=c.get("status") or "ok",
                       created_at=c.get("created_at") or now,
                       stats=c.get("stats") or {"shown": 0, "helped": 0, "not_helped": 0})
            upd.append(doc)
    for i in range(0, len(new), 200):
        await db.willy_answers.insert_many(new[i:i + 200])
    for i in range(0, len(upd), 200):
        part = upd[i:i + 200]
        await db.willy_answers.delete_many({"key": {"$in": [d["key"] for d in part]}, "origin": "seed"})
        await db.willy_answers.insert_many(part)
    # a seed answer the code no longer has (oligarchs, freight routes…) is switched off; admin answers stay
    keys = {a["key"] for a in all_seed()}
    stale = [k for k, c in cur.items() if c.get("origin") == "seed" and k not in keys and c.get("enabled", True)]
    if stale:
        await db.willy_answers.update_many({"key": {"$in": stale}, "origin": "seed"},
                                           {"$set": {"enabled": False, "status": "retired", "updated_at": now}})
    n = len(new) + len(upd) + len(stale)
    if n:
        await _index.bump(db)
    return n


# ───────────── recipe versions → stored answers (M12/M14) ─────────────
# Business/resource answers quote the recipe tables. A published or rolled-back recipe version must reach
# db.willy_answers once, whichever worker installs it first. `willy_meta` keeps the recipe version the stored answers
# were built from ({_id: "recipes", version}) and a short lease ({_id: "seed_lock"}) so two workers never seed at once.
LEASE_SECONDS = 120


async def _lease(db):
    from datetime import timedelta
    from pymongo.errors import DuplicateKeyError
    now = datetime.now(timezone.utc)
    token = str(uuid.uuid4())
    try:
        # matched (free or expired) or inserted: the lease is ours; a live lease makes the upsert collide
        await db.willy_meta.update_one(
            {"_id": "seed_lock", "$or": [{"until": None}, {"until": {"$lt": now}}]},
            {"$set": {"until": now + timedelta(seconds=LEASE_SECONDS), "token": token}}, upsert=True)
    except DuplicateKeyError:
        return None                                   # another worker is seeding
    return token


async def _release(db, token):
    await db.willy_meta.update_one({"_id": "seed_lock", "token": token}, {"$set": {"until": None}})


async def recipes_version(db):
    row = await db.willy_meta.find_one({"_id": "recipes"}, {"version": 1})
    return None if row is None else row.get("version")


async def refresh(db, recipe_version=None, *, wait: float = 0.0, only_if_behind: bool = False):
    """seed() under the lease; records the recipe version the answers now quote. None = another worker holds it."""
    import asyncio
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait
    token = await _lease(db)
    while token is None and loop.time() < deadline:
        await asyncio.sleep(0.2)
        token = await _lease(db)
    if token is None:
        return None
    try:
        if recipe_version is not None and only_if_behind:
            done = await recipes_version(db)
            if done is not None and done >= recipe_version:
                return 0                              # the previous holder already seeded this version
        n = await seed(db)
        if recipe_version is not None:
            await db.willy_meta.update_one({"_id": "recipes"}, {"$max": {"version": int(recipe_version)}}, upsert=True)
        return n
    finally:
        await _release(db, token)


async def sync_recipes(db, version, *, wait: float = 0.0, require_seeded: bool = False) -> bool:
    """Bring the stored answers to recipe `version`. `require_seeded`: a worker that merely noticed a new version
    leaves a never-seeded base to the start-up seed. True when the answers quote `version` (or newer)."""
    if version is None:
        return False
    done = await recipes_version(db)
    if done is not None and done >= version:
        return True
    if require_seeded and done is None:
        return False
    return await refresh(db, version, wait=wait, only_if_behind=True) is not None
