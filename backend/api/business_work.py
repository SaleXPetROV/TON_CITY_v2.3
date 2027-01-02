"""The work shift and what a business needs to run."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends

import quests as quest_engine
from business_config import get_consumption_breakdown, check_resource_requirements
from core.business_rules import SHIFT_DURATION_HOURS, shift_is_active as _shift_is_active
from api.access import get_current_user
from api.base import db
from api.business_sales import _owner_stock
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== BUSINESS RESOURCE CHECK ====================

@api_router.post("/businesses/check-resources")
async def check_all_business_resources():
    """
    Check all businesses for resource requirements and stop those without resources.
    This should be called by a scheduled task.
    """
    businesses = await db.businesses.find({}, {"_id": 0}).to_list(1000)
    
    stopped = []
    warnings = []
    
    for biz in businesses:
        biz_type = biz.get("business_type")
        level = biz.get("level", 1)
        available = await _owner_stock(biz)                    # the owner's real warehouse
        
        status = check_resource_requirements(biz_type, level, available)
        
        if not status["can_operate"]:
            # Stop the business
            await db.businesses.update_one(
                {"id": biz["id"]},
                {"$set": {
                    "is_active": False,
                    "stopped_reason": "missing_resources",
                    "stopped_at": datetime.now(timezone.utc).isoformat(),
                    "missing_resources": status["missing"]
                }}
            )
            stopped.append({
                "business_id": biz["id"],
                "type": biz_type,
                "missing": status["missing"]
            })
        elif status["missing"]:
            warnings.append({
                "business_id": biz["id"],
                "type": biz_type,
                "low_resources": status["missing"]
            })
    
    return {
        "checked": len(businesses),
        "stopped": len(stopped),
        "warnings": len(warnings),
        "stopped_businesses": stopped,
        "warning_businesses": warnings
    }

@api_router.post("/business/{business_id}/restart")
async def restart_business(business_id: str, current_user: User = Depends(get_current_user)):
    """Restart a stopped business after resources are added"""
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    
    # Check ownership
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    user_id = user.get("id")
    
    if business.get("owner") != user_id and business.get("owner") != current_user.wallet_address:
        raise HTTPException(status_code=403, detail="Not your business")
    
    # Check resources again — the owner's real warehouse
    available = await _owner_stock(business)
    status = check_resource_requirements(business.get("business_type"), business.get("level", 1), available)
    
    if not status["can_operate"]:
        raise HTTPException(status_code=400, detail=f"Still missing resources: {status['missing']}")
    
    # Restart
    await db.businesses.update_one(
        {"id": business_id},
        {"$set": {
            "is_active": True,
            "stopped_reason": None,
            "stopped_at": None,
            "missing_resources": None,
            "restarted_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    return {"status": "restarted", "business_id": business_id}


# ==================== WORK SHIFT (8h) ====================


# The shift rule lives in core/business_rules.py (one copy for the whole game).


@api_router.post("/business/{business_id}/start-shift")
async def start_business_shift(business_id: str, current_user: User = Depends(get_current_user)):
    """Start an 8-hour work shift for a single business.

    Fixes the shift start time and begins a countdown. While the shift runs the
    business has status 'active' and produces/wears as usual. Once the timer
    expires the business becomes 'idle' (простаивает) and stops wearing until
    the owner starts a new shift."""
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")

    # Only non-empty identifiers: {"wallet_address": None} would match ANY
    # wallet-less user and break the shift for every email-only player.
    user = current_user.record
    if user is None:
        _ss_or = [{"id": current_user.id}] + ([{"wallet_address": current_user.wallet_address}] if current_user.wallet_address else [])
        user = await db.users.find_one({"$or": _ss_or}, {"_id": 0})
    user_id = user.get("id") if user else current_user.id

    if not user or business.get("owner") not in {v for v in (user_id, user.get("wallet_address")) if v}:
        raise HTTPException(status_code=403, detail="Not your business")

    durability = business.get("durability", 100)
    try:
        durability = float(durability)
    except (ValueError, TypeError):
        durability = 100.0
    if durability <= 0:
        # Frontend maps this code to a localized message.
        raise HTTPException(status_code=400, detail="durability_zero")

    # Resource availability check: a shift cannot start if the owner lacks the
    # input resources the business consumes.
    try:
        biz_type = business.get("business_type", "")
        biz_level = business.get("level", 1)
        consumption = get_consumption_breakdown(biz_type, biz_level) or {}
        user_resources = (user or {}).get("resources", {}) or {}
        missing = []
        for resource, daily_amount in consumption.items():
            needed_for_tick = (float(daily_amount) / 24.0)
            if needed_for_tick > 0 and float(user_resources.get(resource, 0)) < needed_for_tick:
                missing.append({"resource": resource, "have": round(float(user_resources.get(resource, 0) or 0), 2),
                                "per_shift": int(-(-float(daily_amount) * SHIFT_DURATION_HOURS // 24))})
        if missing:
            # say WHAT is missing (the player used to get just «not enough resources»)
            raise HTTPException(status_code=400, detail={"code": "no_resources", "missing": missing})
    except HTTPException:
        raise
    except (ValueError, TypeError) as exc:
        raise HTTPException(409, detail="invalid_resource_balance") from exc

    now = datetime.now(timezone.utc)
    ends_at = now + timedelta(hours=SHIFT_DURATION_HOURS)
    # shifts_started — the free-lease report counts shifts; pressing «start» during a running shift is not a new one
    await db.businesses.update_one(
        {"id": business_id},
        {**({} if _shift_is_active(business, now) else {"$inc": {"shifts_started": 1}}), "$set": {
            "shift_started_at": now.isoformat(),
            "shift_ends_at": ends_at.isoformat(),
            # Reset the production / wear clocks so a business that has been idle
            # for a while doesn't get a huge production/wear burst on restart.
            "last_tick": now.isoformat(),
            "last_wear_update": now.isoformat(),
            "is_active": True,
            "work_status": "working",
            "work_status_reason": None,
        }}
    )
    quest_engine.fire(user or current_user.id, "shift_start", 1, unique=f"shift:{business_id}:{now.isoformat()}")
    return {
        "status": "started",
        "business_id": business_id,
        "shift_started_at": now.isoformat(),
        "shift_ends_at": ends_at.isoformat(),
        "shift_active": True,
        "shift_remaining_seconds": SHIFT_DURATION_HOURS * 3600,
        "shift_duration_hours": SHIFT_DURATION_HOURS,
    }


@api_router.get("/i18n/dev-notice")
async def get_dev_notice(lang: str = "ru"):
    """Return the localized 'feature in development' notice.

    Uses the shared translation service (LibreTranslate when configured, with an
    LLM fallback) and caches the result in Mongo so repeat calls are instant."""
    base = "Функция в разработке"
    if not lang or lang == "ru":
        return {"text": base, "lang": "ru"}
    try:
        from translation_service import translate_cached
        text = await translate_cached(db, base, lang, "ru")
    except Exception:
        text = base
    return {"text": text or base, "lang": lang}
