"""The island blackout event."""
import uuid
from typing import Any, Dict
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Depends
from pydantic import Field, BaseModel

from api.access import get_admin_user, get_current_user
from api.base import db
from api.models import User

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


# ═══════════════════════ Блэкаут острова (blackout.py) ═══════════════════════
_BLACKOUT_ERR = {
    "no_event": "Блэкаута сейчас нет", "ended": "Время блэкаута вышло", "bad_district": "Нет такого района",
    "already_lit": "Этот район уже светится", "not_needed": "Этому району этот ресурс не нужен",
    "filled": "Этого ресурса району уже хватает", "no_resource": "На складе нет этого ресурса",
}


class BlackoutGift(BaseModel):
    district: int
    resource: str
    qty: int = Field(gt=0, le=10_000_000)


@api_router.get("/blackout")
async def blackout_state(current_user: User = Depends(get_current_user)):
    import blackout as _bk
    return await _bk.state(db, {"id": current_user.id, "username": current_user.username})


@api_router.post("/blackout/contribute")
async def blackout_contribute(data: BlackoutGift, current_user: User = Depends(get_current_user)):
    import blackout as _bk
    try:
        res = await _bk.contribute(db, {"id": current_user.id, "username": current_user.username},
                                   data.district, data.resource, data.qty)
    except _bk.BlackoutError as e:
        raise HTTPException(status_code=400, detail={"code": str(e), "message": _BLACKOUT_ERR.get(str(e), str(e))})
    return {**res, "state": await _bk.state(db, {"id": current_user.id, "username": current_user.username})}


@admin_router.get("/blackout")
async def admin_blackout(admin: User = Depends(get_admin_user)):
    import blackout as _bk
    hist = []
    async for ev in db.blackout_events.find({}, {"_id": 0}).sort("started_at", -1).limit(20):
        p = _bk._pub_event(ev)
        rewards = 0.0
        async for r in db.blackout_players.aggregate([{"$match": {"event_id": ev["id"]}},
                                                      {"$group": {"_id": None, "reward": {"$sum": "$reward"}, "refund": {"$sum": "$refund"}}}]):
            rewards = round(float(r.get("reward") or 0) + float(r.get("refund") or 0), 2)
        p["paid"] = rewards
        p["value"] = round(float(ev.get("value") or 0), 2)
        p["by"] = ev.get("by")
        hist.append(p)
    return {"settings": await _bk.get_settings(db), "active": (await _bk.state(db))["active"], "history": hist,
            "players_now": await _bk.active_players(db)}


@admin_router.put("/blackout/settings")
async def admin_blackout_settings(body: Dict[str, Any] = Body(...), admin: User = Depends(get_admin_user)):
    import blackout as _bk
    try:
        return await _bk.save_settings(db, body or {})
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Неверное значение")


@admin_router.post("/blackout/start")
async def admin_blackout_start(body: Dict[str, Any] = Body(default={}), admin: User = Depends(get_admin_user)):
    import blackout as _bk
    try:
        ev = await _bk.start(db, by=admin.email or "admin", hours=(body or {}).get("hours"), needs=(body or {}).get("needs"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        await db.admin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "blackout_start", "admin": admin.email,
                                             "details": {"event_id": ev["id"]}, "created_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        pass
    return {"ok": True, "id": ev["id"]}


@admin_router.get("/blackout/plan")
async def admin_blackout_plan(admin: User = Depends(get_admin_user)):
    """A proposal of what each district will need (from the settings and the players now) — the admin edits it
    and starts the blackout with it."""
    import blackout as _bk, random as _r
    s = await _bk.get_settings(db)
    players = await _bk.active_players(db)
    return {"players": players, "per_player_units": s["per_player_units"], "min_units": s["min_units"],
            "needs": _bk.plan_needs(players, s, _r.randint(1, 10 ** 9)),
            "resources": {"tier1": _bk.TIER1, "tier2": _bk.TIER2}}


@admin_router.put("/blackout/needs")
async def admin_blackout_needs(body: Dict[str, Any] = Body(...), admin: User = Depends(get_admin_user)):
    import blackout as _bk
    try:
        ev = await _bk.set_needs(db, (body or {}).get("needs") or {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        await db.admin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "blackout_needs", "admin": admin.email,
                                             "details": {"needs": (body or {}).get("needs")}, "created_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        pass
    return {"ok": True, "status": ev.get("status")}


@admin_router.post("/blackout/stop")
async def admin_blackout_stop(body: Dict[str, Any] = Body(default={}), admin: User = Depends(get_admin_user)):
    """mode «finish»: end now as if the time ran out (dark districts get the penalty); «cancel»: no penalty, 100% refund."""
    import blackout as _bk
    ev = await _bk.current(db)
    if not ev:
        raise HTTPException(status_code=400, detail="Блэкаута сейчас нет")
    mode = (body or {}).get("mode") or "cancel"
    await _bk.finish(db, ev, reason="cancel" if mode == "cancel" else "time")
    try:
        await db.admin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "blackout_stop", "admin": admin.email,
                                             "details": {"event_id": ev["id"], "mode": mode}, "created_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        pass
    return {"ok": True}
