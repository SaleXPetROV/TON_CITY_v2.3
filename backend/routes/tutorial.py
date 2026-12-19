"""Interactive tutorial. Every practice action is local to one user's session."""
import logging
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jwt import PyJWTError
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

import quests
from auth_cookie import CookieOrBearer
from core.auth_tokens import decode_access_token, find_user_by_sub
from core.tutorial import (
    VERSION, T3_REWARD_RESOURCES, account, claimed, complete, isolated, legacy_state,
    now, revision, status_of,
)
from business_config import get_consumption_breakdown, get_production
from city_island import build_city_island
from map_config import CITY_BUSINESSES
from tutorial_steps import TUTORIAL_STEPS, TUTORIAL_STEP_IDS, TOTAL_STEPS, get_next_step, get_step

logger = logging.getLogger(__name__)
security = CookieOrBearer(auto_error=False)


class AdvanceRequest(BaseModel):
    step_id: str
    reason: Optional[str] = None


class FakeBuyPlotRequest(BaseModel):
    x: int
    y: int
    zone: Optional[str] = None
    business_icon: Optional[str] = None
    business_name: Optional[str] = None


class FinishRequest(BaseModel):
    confirm: bool = True
    t3_choice: Optional[str] = None


class BuyLotRequest(BaseModel):
    # The next step lists at least one unit and keeps one to explain boosters.
    amount: int = Field(default=5, ge=2, le=5)


class CreateLotRequest(BaseModel):
    resource_type: str = "neuro_core"
    amount: int = Field(default=4, ge=1, le=4)
    price_per_unit: float = Field(default=1.0, gt=0, le=1_000_000, allow_inf_nan=False)


def _session(user):
    status = status_of(user)
    active = status == "in_progress"
    state = (user.get("tutorial_state") or {}) if active else {}
    public = {key: state[key] for key in (
        "fake_plots", "fake_business_id", "fake_business", "fake_lot_id", "fake_listing",
        "tutorial_plot", "granted_resources",
    ) if key in state}
    # Compatibility alias, never a second spendable balance.
    public["fake_resources"] = dict(public.get("granted_resources") or {})
    return {
        "tutorial_status": status, "tutorial_version": user.get("tutorial_version", VERSION),
        "session_id": user.get("tutorial_session_id"),
        "active": active, "completed": status == "completed", "t3_reward_claimed": claimed(user),
        "current_step_id": (user.get("tutorial_current_step") or "welcome") if active else None,
        "state": public,
        "inventory_review_required": bool((user.get("tutorial_legacy_review") or {}).get("pending")),
    }


def _require_step(user, step_id):
    if status_of(user) != "in_progress" or not isolated(user):
        raise HTTPException(400, "Tutorial is not active")
    if user.get("tutorial_current_step") != step_id or not get_step(step_id):
        raise HTTPException(400, "tutorial_step_mismatch")


async def _move(db, user, step_id, *, fields=None, debit=0):
    """The gate, practice effect and next step share one atomic write."""
    _require_step(user, step_id)
    nxt = get_next_step(step_id)
    if not nxt:
        raise HTTPException(400, "Use /api/tutorial/finish to complete")
    query = revision(user)
    update = {"$set": {"tutorial_current_step": nxt["id"], **(fields or {})}}
    if debit:
        key = "tutorial_state.granted_resources.neuro_core"
        query[key] = {"$gt": debit}  # leave at least one practice unit
        update["$inc"] = {key: -debit}
    result = await db.users.update_one(query, update)
    if not result.modified_count:
        raise HTTPException(409, "tutorial_state_changed")
    return {"ok": True, "previous_step_id": step_id, "current_step_id": nxt["id"]}


async def _pick_plot(db):
    # Match GET /api/island. The current 478-slot map has no empty cells.
    island = await db.islands.find_one({"id": "ton_island"}, {
        "_id": 0, "width": 1, "height": 1, "cells.x": 1, "cells.y": 1, "cells.zone": 1,
        "cells.pre_business": 1, "cells.is_empty": 1,
    }) or build_city_island()
    cx, cy = island["width"] // 2, island["height"] // 2
    candidates = sorted(
        (cell for cell in island["cells"] if cell.get("pre_business") == "helios" or cell.get("is_empty")),
        key=lambda c: abs(int(c["x"]) - cx) + abs(int(c["y"]) - cy),
    )
    if not candidates:
        raise HTTPException(503, "tutorial_plot_unavailable")
    where = {"island_id": "ton_island", "archived": {"$ne": True},
             "$or": [{"x": c["x"], "y": c["y"]} for c in candidates]}
    occupied = set()
    for collection in (db.plots, db.businesses):
        async for record in collection.find(where, {"_id": 0, "x": 1, "y": 1}):
            occupied.add((record["x"], record["y"]))
    # At full occupancy the private overlay still works. No real plot is written.
    cell = next((c for c in candidates if (c["x"], c["y"]) not in occupied), candidates[0])
    return {"x": cell["x"], "y": cell["y"], "zone": cell.get("zone", "outer"), "business_type": "helios"}


async def _finish_tutorial_for_user(db, user, t3_choice=None):
    """Shared by the client, the feature switch and the expiration job."""
    return await complete(db, user, choice=t3_choice)


def _expired(started, cutoff):
    try:
        dt = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)) <= cutoff
    except (ValueError, TypeError):
        return True  # a missing start time must not lock writes permanently


async def auto_complete_expired_tutorials(db, timeout_minutes: int = 20) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=timeout_minutes)
    count = 0
    cursor = db.users.find({"$or": [{"tutorial_active": True}, {"tutorial_status": "in_progress"}]})
    async for user in cursor:
        if not user.get("id") or not _expired(user.get("tutorial_started_at"), cutoff):
            continue
        try:
            choice = None
            if quests.tutorial_enabled() and user.get("onboarding_group") != "quests" and not claimed(user):
                choice = random.choice(sorted(T3_REWARD_RESOURCES))
            result = await _finish_tutorial_for_user(db, user, t3_choice=choice)
            count += int(result["changed"])
        except Exception:
            logger.exception("Could not close expired tutorial for user_id=%s", user.get("id"))
    return count


def create_tutorial_router(db, secret_key: str, algorithm: str = "HS256") -> APIRouter:
    router = APIRouter(prefix="/api/tutorial", tags=["tutorial"])

    async def current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)):
        if not credentials:
            raise HTTPException(401, "Not authenticated")
        try:
            sub = decode_access_token(credentials.credentials, secret_key, algorithm)["sub"]
        except PyJWTError:
            raise HTTPException(401, "Invalid token") from None
        user = await find_user_by_sub(db, sub)
        if not user or not user.get("id"):
            raise HTTPException(404, "User not found")
        return user

    async def fresh(user):
        doc = await db.users.find_one(account(user))
        if not doc:
            raise HTTPException(404, "User not found")
        return doc

    async def normalize(user):
        # Pre-v3 assets were mixed into live storage. Never replay those steps
        # against a new batch, even when the previous client disappeared.
        if legacy_state(user):
            await complete(db, user, reason="legacy")
            return await fresh(user)
        if status_of(user) == "in_progress" and not quests.tutorial_enabled():
            await _finish_tutorial_for_user(db, user)
            return await fresh(user)
        if user.get("tutorial_status") != status_of(user):
            await db.users.update_one(revision(user), {"$set": {"tutorial_status": status_of(user)}})
            return await fresh(user)
        return user

    @router.get("/status")
    async def tutorial_status(user=Depends(current_user)):
        user = await normalize(user)
        group = await quests.onboarding_group(db, user) if quests.tutorial_enabled() else "quests"
        info = _session(user)
        return {
            **info,
            # The existing UI uses completed to suppress the tour in the quests cohort.
            "completed": info["completed"] or (group == "quests" and not info["active"]),
            "current_step": get_step(info["current_step_id"]),
            "total_steps": TOTAL_STEPS, "step_ids": TUTORIAL_STEP_IDS, "steps": TUTORIAL_STEPS,
            "onboarding_mode": "quests" if group == "quests" else "tutorial", "onboarding_group": group,
        }

    @router.post("/start")
    async def tutorial_start(user=Depends(current_user)):
        user = await normalize(user)
        status = status_of(user)
        if status != "not_started":
            return {"ok": True, "already_active": status == "in_progress",
                    "already_completed": status == "completed", **_session(user)}
        if not quests.tutorial_enabled() or await quests.onboarding_group(db, user) == "quests":
            return {"ok": False, "disabled": True, "detail": "tutorial_disabled", **_session(user)}

        session_id = str(uuid.uuid4())
        plot = await _pick_plot(db)
        doc = await db.users.find_one_and_update(
            revision(user),
            {"$set": {
                "tutorial_session_id": session_id, "tutorial_version": VERSION,
                "tutorial_status": "in_progress", "tutorial_active": True, "tutorial_completed": False,
                "tutorial_current_step": "welcome", "tutorial_started_at": now(),
                "tutorial_state": {"tutorial_plot": plot, "fake_plots": [], "fake_lot_id": None,
                                   "granted_resources": {}, "seed_lot_id": str(uuid.uuid4())},
            }},
            return_document=ReturnDocument.AFTER,
        )
        won = doc is not None
        info = _session(doc if won else await fresh(user))
        return {"ok": True, "already_active": not won and info["active"],
                "already_completed": info["completed"], **info}

    @router.post("/advance")
    async def tutorial_advance(data: AdvanceRequest, user=Depends(current_user)):
        _require_step(user, data.step_id)
        if get_step(data.step_id)["gate"] in ("server_action", "db_check"):
            raise HTTPException(400, "tutorial_action_required")
        fields = {}
        if data.step_id == "explain_idle":
            fields = {
                "tutorial_state.granted_resources.biomass": 50,
                "tutorial_state.fake_business.work_status": "working",
                "tutorial_state.fake_business.production.production": get_production("helios", 1),
            }
        return await _move(db, user, data.step_id, fields=fields)

    @router.post("/skip")
    async def tutorial_skip(data: AdvanceRequest, user=Depends(current_user)):
        _require_step(user, data.step_id)
        if not get_step(data.step_id).get("optional"):
            raise HTTPException(400, "This step is not optional")
        return {**await _move(db, user, data.step_id), "skipped_step_id": data.step_id}

    @router.post("/fake-buy-plot")
    async def tutorial_fake_buy_plot(data: FakeBuyPlotRequest, user=Depends(current_user)):
        _require_step(user, "fake_buy_plot")
        plot = user["tutorial_state"]["tutorial_plot"]
        if (data.x, data.y) != (plot["x"], plot["y"]):
            raise HTTPException(400, "tutorial_only_helios_plot")
        biz_id = str(uuid.uuid4())
        cfg = CITY_BUSINESSES["helios"]
        plots = [{**plot, "acquired_at": now(), "business_name": cfg["name"]["en"], "business_icon": cfg["icon"]}]
        business = {
            "id": biz_id, "business_type": "helios", "tutorial": True, "level": 1,
            "work_status": "idle", "durability": 100, "x": data.x, "y": data.y,
            "config": {"name": cfg["name"], "icon": cfg["icon"], "tier": 1, "produces": "energy"},
            "production": {"production": 0, "consumption_breakdown": get_consumption_breakdown("helios", 1)},
        }
        result = await _move(db, user, "fake_buy_plot", fields={
            "tutorial_state.fake_plots": plots, "tutorial_state.fake_business_id": biz_id,
            "tutorial_state.fake_business": business,
        })
        return {**result, "fake_plots": plots, "business_id": biz_id}

    @router.get("/seed-lot")
    async def tutorial_seed_lot(user=Depends(current_user)):
        seed_id = (user.get("tutorial_state") or {}).get("seed_lot_id")
        if not seed_id or status_of(user) != "in_progress":
            return {"ok": True, "lot": None}
        return {"ok": True, "lot": {
            "id": seed_id, "seller_id": "tutorial_bot", "seller_username": "🤖 Tutorial Bot",
            "resource_type": "neuro_core", "amount": 5, "price_per_unit": 0.5, "total_price": 2.5,
            "status": "active", "tutorial": True, "created_at": user.get("tutorial_started_at"),
        }}

    @router.post("/buy-lot")
    async def tutorial_buy_lot(data: BuyLotRequest, user=Depends(current_user)):
        _require_step(user, "buy_lot")
        if not user["tutorial_state"].get("seed_lot_id"):
            raise HTTPException(409, "tutorial_seed_lot_missing")
        result = await _move(db, user, "buy_lot", fields={
            "tutorial_state.seed_lot_id": None, "tutorial_state.granted_resources.neuro_core": data.amount,
        })
        return {**result, "amount": data.amount}

    @router.post("/fake-grant-resource", include_in_schema=False)
    async def tutorial_fake_grant_resource(user=Depends(current_user)):
        raise HTTPException(410, "tutorial_step_retired")

    @router.post("/create-lot")
    async def tutorial_create_lot(data: CreateLotRequest, user=Depends(current_user)):
        _require_step(user, "create_lot")
        if data.resource_type != "neuro_core":
            raise HTTPException(400, "tutorial_only_neuro_core")
        price = round(data.price_per_unit, 6)
        if price <= 0:
            raise HTTPException(400, "tutorial_invalid_price")
        listing = {
            "id": str(uuid.uuid4()), "seller_id": user["id"], "resource_type": "neuro_core",
            "amount": data.amount, "price_per_unit": price, "total_price": round(data.amount * price, 6),
            "status": "active", "tutorial": True, "created_at": now(),
        }
        result = await _move(db, user, "create_lot", debit=data.amount, fields={
            "tutorial_state.fake_lot_id": listing["id"], "tutorial_state.fake_listing": listing,
        })
        return {**result, "listing": listing}

    @router.get("/t3-reward-status")
    async def tutorial_t3_status(user=Depends(current_user)):
        return {"claimed": claimed(user), "available": sorted(T3_REWARD_RESOURCES)}

    @router.post("/finish")
    async def tutorial_finish(data: Optional[FinishRequest] = None, user=Depends(current_user)):
        if status_of(user) != "in_progress":
            return {"ok": True, "already_completed": status_of(user) == "completed", "t3_reward": None}
        choice = data.t3_choice if data else None
        if not quests.tutorial_enabled() or user.get("onboarding_group") == "quests":
            choice = None
        elif not claimed(user) and choice not in T3_REWARD_RESOURCES:
            raise HTTPException(400, "tutorial_t3_choice_required")
        return {**await _finish_tutorial_for_user(db, user, choice), "rolled_back": True}

    @router.post("/mark-skipped")
    async def tutorial_mark_skipped(data: Optional[FinishRequest] = None, user=Depends(current_user)):
        user = await normalize(user)
        if not quests.tutorial_enabled() or await quests.onboarding_group(db, user) == "quests":
            return {"ok": False, "disabled": True, "detail": "tutorial_disabled", "t3_reward": None}
        result = await complete(db, user, reason="skip", choice=data.t3_choice if data else None)
        return {**result, "marked_skipped": bool(result["changed"])}

    @router.post("/abandon")
    async def tutorial_abandon(user=Depends(current_user)):
        return {**await complete(db, user, reason="abandon"), "abandoned": True}

    @router.post("/reset")
    async def tutorial_reset(user=Depends(current_user)):
        # Old clients used this as a replay button. It can only close an active session.
        result = await complete(db, user, reason="reset")
        return {**result, "reset": result["changed"], **_session(await fresh(user))}

    return router
