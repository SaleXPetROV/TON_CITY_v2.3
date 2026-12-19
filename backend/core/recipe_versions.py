"""Publish complete, validated snapshots. Readers install only committed generations."""
from copy import deepcopy
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
import business_config as bc
from core import atomic, wallet

BASE = deepcopy((bc.BUSINESS_LEVELS,bc.UPGRADE_COSTS_TABLE,bc.DURABILITY_OVERRIDES))
_loaded = None


def normalize(kind, old, patch):
    if kind not in BASE[0]:
        raise HTTPException(404,"unknown_business_type")
    data = deepcopy(old)
    for field in ("production","storage","consumption","upgrade"):
        update = patch.get(field,{})
        if not isinstance(update,dict):
            raise ValueError("invalid_recipe_data")
        values = data.setdefault(field,{})
        for level, value in update.items():
            n = bc._positive_units(level)
            if n > 10:
                raise ValueError("invalid_recipe_level")
            key = str(n)
            if field == "upgrade":
                if n < 2 or not isinstance(value,dict):
                    raise ValueError("invalid_upgrade")
                entry = values.setdefault(key,{})
                for k in ("qty","city"):
                    if k in value:
                        entry[k] = bc._positive_units(value[k]) if value[k] != 0 else 0
                if value.get("resource"):
                    if value["resource"] not in bc.RESOURCE_TYPES:
                        raise ValueError("invalid_upgrade_resource")
                    entry["resource"] = value["resource"]
            elif field == "consumption":
                if not isinstance(value,dict) or not value:
                    raise ValueError("invalid_recipe_inputs")
                values.setdefault(key,{}).update(value)
            else:
                values[key] = bc._positive_units(value)
    if "durability" in patch:
        dur = patch["durability"]
        if not isinstance(dur,dict):
            raise ValueError("invalid_durability")
        cleaned = {}
        for name in ("shifts_per_100","repair_cost_per_pct_city","repair_cost_by_level","shifts_by_level"):
            series = name.endswith("by_level")
            raw = dur.get(name,{}) if series else {"1":dur.get(name)}
            if not isinstance(raw,dict):
                raise ValueError("invalid_durability")
            for level,value in raw.items():
                if value is None or value == "":
                    continue
                n = bc._positive_units(level)
                x = round(float(str(value).replace(",",".")),4)
                if n>10 or not (0 < x <= 10000 if name.startswith("shifts") else 0 <= x <= 1000000):
                    raise ValueError("invalid_durability")
                if series:
                    cleaned.setdefault(name,{})[str(n)] = x
                else:
                    cleaned[name] = x
        data["durability"] = cleaned
    bc.merge_recipe(kind, BASE[0][kind], data["production"],data["consumption"],data["storage"],data["upgrade"])
    return data


def prepare(entries):
    levels, costs, durability = deepcopy(BASE)
    for kind, raw in entries.items():
        doc = normalize(kind,{},raw)
        levels[kind] = bc.merge_recipe(kind,levels[kind],doc["production"],doc["consumption"],doc["storage"])
        for n, value in doc["upgrade"].items():
            costs.setdefault(kind,{}).setdefault(int(n),{}).update(value)
        if "durability" in doc:
            durability[kind] = doc["durability"]
    return levels,costs,durability


def install(snapshot):
    """No await between validation and swapping the shared module tables."""
    levels,costs,durability = snapshot
    for target, values in ((bc.BUSINESS_LEVELS,levels),(bc.UPGRADE_COSTS_TABLE,costs),(bc.DURABILITY_OVERRIDES,durability)):
        target.clear()
        target.update(values)
    for kind in levels:
        bc._refresh_recipe(kind)


async def initialize(db):
    async def work(store):
        if await store.recipe_head.find_one({"_id":"active"}):
            return
        entries = {}
        async for row in store.business_config_overrides.find({}):
            kind = row["business_type"]
            kind = bc.BUSINESS_KEY_MAP.get(kind,kind)
            if kind in entries:
                raise ValueError("duplicate_legacy_override")
            entries[kind] = normalize(kind,{},row)
        await store.recipe_versions.insert_one({"_id":0,"entries":entries,"created_at":wallet.utc()})
        await store.recipe_head.insert_one({"_id":"active","version":0})
    try:
        await atomic.run(db,work)
    except DuplicateKeyError:
        if not await db.recipe_head.find_one({"_id":"active"}):
            raise


async def sync(db, bootstrap=False):
    global _loaded
    head = await db.recipe_head.find_one({"_id":"active"})
    if not head and bootstrap:
        await initialize(db)
        head = await db.recipe_head.find_one({"_id":"active"})
    if not head:
        if _loaded and _loaded[0] == db.name:
            raise RuntimeError("recipe_head_missing")
        return None
    version = head["version"]
    if _loaded and _loaded[0] == db.name and _loaded[1] >= version:
        return _loaded[1]
    row = await db.recipe_versions.find_one({"_id":version})
    if not row:
        raise RuntimeError("recipe_version_missing")
    if _loaded and _loaded[0] == db.name and _loaded[1] >= version:
        return _loaded[1]
    install(prepare(row["entries"]))
    _loaded = db.name,version
    return version


async def publish(db, actor, expected, kind=None, payload=None, *, restore=None):
    if type(expected) is not int or expected < 0:
        raise HTTPException(409,"Загрузите актуальную версию таблиц")
    target = expected if restore is None else restore
    if target < 0 or (restore is not None and restore >= expected):
        raise HTTPException(422,"invalid_rollback_version")
    async def work(store):
        head = await store.recipe_head.update_one({"_id":"active","version":expected},{"$inc":{"version":1}})
        if not head.modified_count:
            raise HTTPException(409,"Таблицы уже изменены. Обновите страницу перед сохранением.")
        source = await store.recipe_versions.find_one({"_id":target})
        if not source:
            raise HTTPException(404,"recipe_version_missing")
        entries = source["entries"]
        if restore is None:
            key = bc.BUSINESS_KEY_MAP.get(kind,kind)
            entries[key] = normalize(key, entries.get(key,{}), payload)
        prepare(entries)
        await store.recipe_versions.insert_one({"_id":expected+1,"parent":expected,"restored_from":restore,
            "updated_by":actor,"created_at":wallet.utc(),"entries":entries,"changed":kind})
    try:
        await atomic.run(db,work)
    except (ValueError,TypeError,OverflowError) as exc:
        raise HTTPException(422,"Некорректные значения производственной таблицы") from exc
    return await sync(db)
