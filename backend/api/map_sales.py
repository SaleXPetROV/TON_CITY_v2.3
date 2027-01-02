"""What is on sale on the map: trading schedule and the presale list (new lots are added by city_waves.py)."""
from typing import Optional, Any, Dict, List
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from api.access import get_admin_user
from api.base import db
from api.models import User

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


# ─────────────────────────── Trading schedule (per-zone) ───────────────────────────
TRADING_ZONES = ["core", "center", "middle", "outer"]


class TradingSchedulePayload(BaseModel):
    zones: Dict[str, Optional[str]] = {}


@api_router.get("/trading-schedule")
async def get_trading_schedule():
    """Public: per-zone trading open times (ISO UTC strings or null)."""
    doc = await db.admin_settings.find_one({"type": "trading_schedule"}, {"_id": 0})
    zones = (doc or {}).get("zones") or {}
    return {"zones": {z: zones.get(z) for z in TRADING_ZONES}}


@admin_router.post("/trading-schedule")
async def set_trading_schedule(payload: TradingSchedulePayload, admin: User = Depends(get_admin_user)):
    """Admin: set per-zone trading open times. Accepts ISO UTC strings or null."""
    zones = {}
    for z in TRADING_ZONES:
        val = (payload.zones or {}).get(z)
        if not val:
            zones[z] = None
            continue
        try:
            dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            zones[z] = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid datetime for zone {z}")
    await db.admin_settings.update_one(
        {"type": "trading_schedule"},
        {"$set": {"zones": zones, "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    return {"zones": zones}


# ─────────────────────────── Presale (admin-curated first-sale lot) ───────────────────────────
# The presale flow lets admins hand-pick a set of plots on a map that will be
# offered for sale at a scheduled time. All OTHER cells that still carry a
# `pre_business` (i.e. would normally show a "Buy" button) get their button
# replaced with a labelled placeholder — `coming_epoch_2` / `sold_out` /
# `unavailable` — while the presale is active.
#
# Persistence: single doc in `admin_settings` with `type="presale"`.
# {
#   "type": "presale",
#   "map_id": "ton_island",
#   "businesses": [{"type":"helios","count":5}, ...]      # admin's draft
#   "selected_plots": [{"x":3,"y":2,"business_type":"helios"}, ...],
#   "unavailable_label": "coming_epoch_2"|"sold_out"|"unavailable",
#   "opens_at": ISO UTC | null,
#   "active": bool,
#   "approved_at": ISO | null,
#   "updated_at": ISO,
# }

PRESALE_LABELS = {"coming_epoch_2", "sold_out", "unavailable"}


class PresaleBusinessItem(BaseModel):
    type: str
    count: int
    district: Optional[int] = None      # the district the plots are picked in (None = anywhere on the map)


class PresaleSelectPayload(BaseModel):
    map_id: str = "ton_island"
    businesses: List[PresaleBusinessItem] = []
    # set → only this district is (re)selected; the plots and plans of the other districts stay as they are
    only_district: Optional[int] = None


class PresaleApprovePayload(BaseModel):
    opens_at: Optional[str] = None
    unavailable_label: str = "coming_epoch_2"
    map_id: str = "ton_island"


async def _presale_get_doc():
    return await db.admin_settings.find_one({"type": "presale"}, {"_id": 0})


def _presale_public_view(doc: Optional[dict]) -> dict:
    # `buy_button_text` is always exposed (even when the presale is inactive)
    # because the map needs it to replace the Buy button on non-presale plots.
    btn = ((doc or {}).get("buy_button_text") or "")
    if not doc or not doc.get("active"):
        return {"active": False, "buy_button_text": btn}
    return {
        "active": True,
        "map_id": doc.get("map_id") or "ton_island",
        "opens_at": doc.get("opens_at"),
        "unavailable_label": doc.get("unavailable_label") or "coming_epoch_2",
        "selected_plots": doc.get("selected_plots") or [],
        "buy_button_text": btn,
    }


@api_router.get("/presale/config")
async def get_presale_config_public():
    """Public: current active presale config used by the map to render
    selected plots with a gold tint + countdown, and to swap the Buy button
    for the admin-picked placeholder on all other cells."""
    doc = await _presale_get_doc()
    return _presale_public_view(doc)


async def _presale_annotate(doc: dict, map_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """The presale plots against the map as it is NOW: each gets its `district`, `sold` (a player owns it) and
    `stale` (the cell is gone / empty / holds another business — a plot chosen on an older layout of the map).
    Only plots neither sold nor stale are «в пресейле»."""
    map_id = map_id or doc.get("map_id") or "ton_island"
    isl = await db.islands.find_one({"id": map_id}, {"_id": 0, "cells.x": 1, "cells.y": 1, "cells.district": 1,
                                                     "cells.pre_business": 1, "cells.is_empty": 1})
    cells = {(c.get("x"), c.get("y")): c for c in ((isl or {}).get("cells") or [])}
    sold = set()
    async for p in db.plots.find({"island_id": map_id, "owner": {"$type": "string"}}, {"_id": 0, "x": 1, "y": 1}):
        sold.add((p.get("x"), p.get("y")))
    out = []
    for p in doc.get("selected_plots") or []:
        p = dict(p)
        xy = (p.get("x"), p.get("y"))
        c = cells.get(xy)
        if p.get("district") is None and c:
            p["district"] = c.get("district")
        p["stale"] = bool(cells) and (not c or bool(c.get("is_empty")) or c.get("pre_business") != p.get("business_type"))
        p["sold"] = xy in sold
        out.append(p)
    return out


def _presale_rows(plots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """«Выставлено» per (district, business): the plots really on sale now (not sold, not stale)."""
    cnt: Dict[Any, int] = {}
    for p in plots:
        if p.get("sold") or p.get("stale") or not p.get("business_type"):
            continue
        k = (p.get("district"), p["business_type"])
        cnt[k] = cnt.get(k, 0) + 1
    return [{"type": t, "count": n, "district": d} for (d, t), n in cnt.items()]


@admin_router.get("/presale")
async def admin_get_presale(admin: User = Depends(get_admin_user)):
    doc = await _presale_get_doc() or {}
    sel = [p for p in await _presale_annotate(doc) if not p.get("stale")]
    return {
        "map_id": doc.get("map_id") or "ton_island",
        # what is really on sale now (the saved plan may be older: its plots were bought since)
        "businesses": _presale_rows(sel),
        # only the plots on sale now; the ones bought by players are counted apart (they come back to the presale
        # by themselves when a level-0 lease ends)
        "selected_plots": [p for p in sel if not p.get("sold")],
        "sold_count": sum(1 for p in sel if p.get("sold")),
        "unavailable_label": doc.get("unavailable_label") or "coming_epoch_2",
        "opens_at": doc.get("opens_at"),
        "active": bool(doc.get("active")),
        "approved_at": doc.get("approved_at"),
        "buy_button_text": doc.get("buy_button_text") or "",
    }


@admin_router.get("/presale/ready-buyers")
async def admin_presale_ready_buyers(admin: User = Depends(get_admin_user)):
    """Count of users whose in-app balance is ≥ 5 TON (i.e. topped up and
    ready to buy a plot). Shown in the admin panel as
    'Пополненных балансов: N'."""
    count = await db.users.count_documents({"balance_ton": {"$gte": 5}})
    return {"count": int(count)}


@admin_router.post("/presale/select-plots")
async def admin_presale_select_plots(payload: PresaleSelectPayload, admin: User = Depends(get_admin_user)):
    """Randomly pick, on the requested map, exactly `count` free cells for
    each requested business type. Persists the picks as the draft
    `selected_plots` list. Overwrites any previous selection.

    A cell counts as free only if:
      • it has a `pre_business` and is not `is_empty`,
      • no user has purchased it (checked against the `plots` collection —
        island cell docs don't track ownership themselves),
      • it is not already in the current draft's `selected_plots` (guards
        against duplicate picks within the same request).

    Additionally, the same business type cannot be requested twice in a
    single payload, and `count` cannot exceed the available free supply.
    """
    map_id = (payload.map_id or "ton_island").strip() or "ton_island"
    island = await db.islands.find_one({"id": map_id}, {"_id": 0, "cells": 1})
    if not island or not island.get("cells"):
        raise HTTPException(status_code=404, detail=f"Map '{map_id}' not found")

    # Load coords of every cell that has been purchased by a real user.
    purchased_coords: set = set()
    async for p in db.plots.find(
        {"island_id": map_id, "owner": {"$type": "string"}},
        {"_id": 0, "x": 1, "y": 1},
    ):
        purchased_coords.add((p.get("x"), p.get("y")))

    # Group free cells by pre_business type. A cell is free if it has NO
    # purchased plot record AND is NOT flagged empty.
    # free cells per (district, type) — a district of the new map, or None for the whole map
    free_by_key: Dict[Any, List[Dict[str, int]]] = {}
    for cell in island["cells"]:
        if cell.get("is_empty"):
            continue
        biz = cell.get("pre_business")
        if not biz:
            continue
        if (cell.get("x"), cell.get("y")) in purchased_coords:
            continue
        c = {"x": cell["x"], "y": cell["y"], "district": cell.get("district")}
        free_by_key.setdefault((cell.get("district"), biz), []).append(c)
        free_by_key.setdefault((None, biz), []).append(c)

    def _pool_name(item):
        return f"'{item.type}'" + (f" в районе {item.district}" if item.district else "")

    only = payload.only_district
    items = [i for i in payload.businesses if i.type and (only is None or i.district == only)]

    # Enforce: no duplicate (district, business type) in a single request.
    seen_types: set = set()
    for item in items:
        key = (item.district, item.type)
        if key in seen_types:
            raise HTTPException(
                status_code=400,
                detail=f"Вид бизнеса {_pool_name(item)} указан несколько раз — уберите дубликаты",
            )
        seen_types.add(key)

    doc = await _presale_get_doc() or {}
    # the plots chosen before, checked against the map as it is now; a plot of an older layout (the cell is now
    # another business / empty) is dropped — it is not «в пресейле» and must not be counted or kept
    existing = [{k: v for k, v in p.items() if k not in ("sold", "stale")}
                for p in await _presale_annotate(doc, map_id) if not p.get("stale")]
    # Presale plots bought by players stay in the list (not counted as «в пресейле»): when a level-0 lease ends the
    # business is removed and the plot is on sale again by itself.
    kept: List[Dict[str, Any]] = [p for p in existing if (p.get("x"), p.get("y")) in purchased_coords]
    kept_rows: List[Dict[str, Any]] = []
    if only is not None:
        # the other districts keep their unsold plots and their plans as they are
        kept += [p for p in existing if p.get("district") != only and (p.get("x"), p.get("y")) not in purchased_coords]
        kept_rows = [{"type": r.type, "count": max(0, int(r.count or 0)), "district": r.district}
                     for r in payload.businesses if r.type and r.district != only and int(r.count or 0) > 0]

    selected: List[Dict[str, Any]] = list(kept)
    errors: List[str] = []
    taken: set = {(p.get("x"), p.get("y")) for p in kept}
    saved_rows: List[Dict[str, Any]] = []
    import random as _random
    # district rows first, then «anywhere» rows, so the same cell is never picked twice. The unsold plots already in
    # the presale are kept first (the selection does not reshuffle), new ones are added at random. More than there is
    # free (the plots were sold since the plan was made) → as many as are free, with a warning, instead of refusing.
    for item in sorted(items, key=lambda i: i.district is None):
        want = max(0, int(item.count or 0))
        if want <= 0:
            continue
        mine = [p for p in existing if p.get("business_type") == item.type
                and (item.district is None or p.get("district") == item.district)
                and (p.get("x"), p.get("y")) not in purchased_coords and (p.get("x"), p.get("y")) not in taken]
        keep_now = mine[:want]
        for p in keep_now:
            taken.add((p.get("x"), p.get("y")))
            selected.append(p)
        rest = want - len(keep_now)
        pool = [c for c in free_by_key.get((item.district, item.type), []) if (c["x"], c["y"]) not in taken]
        if rest > len(pool):
            got = len(keep_now) + len(pool)
            errors.append(f"{_pool_name(item)}: свободно только {got}, выставлено {got} вместо {want}")
            rest = len(pool)
            want = got
        for c in (_random.sample(pool, rest) if rest > 0 else []):
            taken.add((c["x"], c["y"]))
            selected.append({"x": c["x"], "y": c["y"], "business_type": item.type, "district": c.get("district")})
        if want > 0:
            saved_rows.append({"type": item.type, "count": want, "district": item.district})

    now_iso = datetime.now(timezone.utc).isoformat()
    await db.admin_settings.update_one(
        {"type": "presale"},
        {"$set": {
            "map_id": map_id,
            "businesses": kept_rows + saved_rows,
            "selected_plots": selected,
            "updated_at": now_iso,
        }},
        upsert=True,
    )
    for p in selected:
        p["sold"] = (p.get("x"), p.get("y")) in purchased_coords
    return {"ok": True, "selected_plots": [p for p in selected if not p["sold"]], "businesses": _presale_rows(selected),
            "sold_count": sum(1 for p in selected if p["sold"]), "warnings": errors}


@admin_router.post("/presale/approve")
async def admin_presale_approve(payload: PresaleApprovePayload, admin: User = Depends(get_admin_user)):
    """Activate the presale: locks in the previously-selected plots, saves
    `opens_at` (ISO UTC) and the label to show on all other cells."""
    label = payload.unavailable_label
    if label not in PRESALE_LABELS:
        raise HTTPException(status_code=400, detail=f"unavailable_label must be one of {sorted(PRESALE_LABELS)}")
    opens_iso: Optional[str] = None
    if payload.opens_at:
        try:
            dt = datetime.fromisoformat(str(payload.opens_at).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            opens_iso = dt.astimezone(timezone.utc).isoformat()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid opens_at datetime")
    doc = await _presale_get_doc() or {}
    if not doc.get("selected_plots"):
        raise HTTPException(status_code=400, detail="Сначала нажмите «Выбрать поля» — выбранных полей нет")
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.admin_settings.update_one(
        {"type": "presale"},
        {"$set": {
            "map_id": payload.map_id or doc.get("map_id") or "ton_island",
            "opens_at": opens_iso,
            "unavailable_label": label,
            "active": True,
            "approved_at": now_iso,
            "updated_at": now_iso,
        }},
        upsert=True,
    )
    return {"ok": True}


@admin_router.get("/presale/inventory")
async def admin_presale_inventory(map_id: str = "ton_island", admin: User = Depends(get_admin_user)):
    """Per-business inventory on the requested map: how many free cells of
    each pre_business type are available for presale. Frontend uses this to
    populate the business dropdown and show max-available hints.

    A cell counts as free only if it hasn't been purchased by a real user
    (checked via the `plots` collection — island cell docs themselves don't
    persist ownership)."""
    from ton_island import CITY_BUSINESSES as _CB
    island = await db.islands.find_one({"id": map_id}, {"_id": 0, "cells": 1})
    if not island or not island.get("cells"):
        raise HTTPException(status_code=404, detail=f"Map '{map_id}' not found")

    # Coords of every purchased plot on this map (with a real owner).
    purchased_coords: set = set()
    async for p in db.plots.find(
        {"island_id": map_id, "owner": {"$type": "string"}},
        {"_id": 0, "x": 1, "y": 1},
    ):
        purchased_coords.add((p.get("x"), p.get("y")))

    free: Dict[str, int] = {}
    total: Dict[str, int] = {}
    for cell in island["cells"]:
        biz = cell.get("pre_business")
        if not biz:
            continue
        total[biz] = total.get(biz, 0) + 1
        if (cell.get("x"), cell.get("y")) in purchased_coords:
            continue
        free[biz] = free.get(biz, 0) + 1
    items = []
    for biz_type, meta in _CB.items():
        items.append({
            "type": biz_type,
            "name_ru": (meta.get("name") or {}).get("ru", biz_type),
            "name_en": (meta.get("name") or {}).get("en", biz_type),
            "icon": meta.get("icon", "🏢"),
            "tier": meta.get("tier", 1),
            "free": free.get(biz_type, 0),
            "total": total.get(biz_type, 0),
        })
    # Only expose types that actually exist on the map
    items = [i for i in items if i["total"] > 0]
    items.sort(key=lambda i: (i["tier"], i["type"]))
    # the same counts per district of the new map (the presale is set up district by district)
    by_d: Dict[str, Dict[str, Dict[str, int]]] = {}
    sizes: Dict[str, str] = {}
    for cell in island["cells"]:
        biz, d = cell.get("pre_business"), cell.get("district")
        if not biz or d is None:
            continue
        sizes.setdefault(biz, cell.get("size") or f"{cell.get('w', 1)}x{cell.get('h', 1)}")
        x = by_d.setdefault(str(d), {}).setdefault(biz, {"total": 0, "free": 0})
        x["total"] += 1
        if (cell.get("x"), cell.get("y")) not in purchased_coords:
            x["free"] += 1
    districts = []
    if by_d:
        try:
            from city_island import load_layout
            from city_districts import get_config as _dcfg
            names = {str(d["id"]): d.get("name") for d in load_layout().get("districts", [])}
            unlocked = (await _dcfg(db)).get("unlocked", {})
        except Exception:
            names, unlocked = {}, {}
        for d in sorted(by_d, key=int):
            districts.append({"id": int(d), "name": names.get(d) or f"Район {d}", "unlocked": unlocked.get(d, True) is not False,
                              "total": sum(v["total"] for v in by_d[d].values()), "free": sum(v["free"] for v in by_d[d].values())})
    for i in items:
        i["size"] = sizes.get(i["type"])
    return {"map_id": map_id, "businesses": items, "by_district": by_d, "districts": districts}


@admin_router.post("/presale/reset")
async def admin_presale_reset(admin: User = Depends(get_admin_user)):
    """Wipe the presale config (draft + active state). The GLOBAL custom
    Buy-button text is preserved because it's an independent setting, not part
    of the presale draft."""
    await db.admin_settings.update_one(
        {"type": "presale"},
        {"$unset": {
            "map_id": "", "businesses": "", "selected_plots": "",
            "unavailable_label": "", "opens_at": "", "active": "",
            "approved_at": "", "updated_at": "",
        }},
    )
    return {"ok": True}


class PresaleButtonTextPayload(BaseModel):
    buy_button_text: str = ""


@admin_router.post("/presale/button-text")
async def admin_presale_set_button_text(payload: PresaleButtonTextPayload, admin: User = Depends(get_admin_user)):
    """Set the ONE global custom replacement text for the map's "Купить" button.
    Stored verbatim (no i18n). Empty value => default "Купить" is shown."""
    text = (payload.buy_button_text or "").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.admin_settings.update_one(
        {"type": "presale"},
        {"$set": {"buy_button_text": text, "updated_at": now_iso}},
        upsert=True,
    )
    return {"ok": True, "buy_button_text": text}
