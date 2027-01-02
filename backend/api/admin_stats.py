"""Admin: server load, automatic collection, system events."""
from typing import Dict
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from core import ttl_cache
from background_tasks import trigger_auto_collection_now
from business_config import RESOURCE_TYPES, get_production, BUSINESSES, BUSINESS_KEY_MAP, get_consumption_breakdown
from api.access import get_admin_user
from api.base import db, logger
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


@admin_router.get("/load-stats")
async def admin_load_stats(admin: User = Depends(get_admin_user)):
    return await ttl_cache.ready("admin:load_stats", 15, _count_load_stats, owner=db)


async def _count_load_stats() -> dict:
    """Aggregate production / consumption per resource across all active businesses.
    
    For each resource type, computes:
      • produced — sum of base hourly production across all businesses (level + buffs ignored,
        baseline view; matches what businesses *would* output at current level)
      • consumed — sum of hourly consumption across all businesses that require this resource
      • load — `consumed / produced * 100` rounded to 1 decimal (0% if produced == 0;
        capped at 100% display when consumption exceeds production)
    
    Used by Admin → Данные → Нагрузка subsection to spot bottleneck resources.
    """
    bizs = await db.businesses.find({}, {"_id": 0, "business_type": 1, "level": 1, "is_active": 1}).to_list(10000)
    produced: Dict[str, float] = {}
    consumed: Dict[str, float] = {}
    
    for b in bizs:
        bt = b.get("business_type") or ""
        lvl = int(b.get("level") or 1)
        cfg = BUSINESSES.get(bt) or BUSINESSES.get(BUSINESS_KEY_MAP.get(bt, bt)) or {}
        produces_resource = cfg.get("produces")
        # production
        if produces_resource:
            try:
                produced[produces_resource] = produced.get(produces_resource, 0.0) + float(get_production(bt, lvl) or 0)
            except Exception:
                pass
        # consumption breakdown — covers multi-resource recipes
        try:
            breakdown = get_consumption_breakdown(bt, lvl) or {}
            for res, amt in breakdown.items():
                consumed[res] = consumed.get(res, 0.0) + float(amt or 0)
        except Exception:
            pass
    
    # Total holdings per resource across ALL users' warehouses (user.resources
    # already aggregates business storage). Floored to whole units to match UI.
    available: Dict[str, float] = {}
    async for row in db.users.aggregate([
            {"$group": {"_id": None, **{code: {"$sum": {"$trunc": {"$convert": {
                "input": f"$resources.{code}", "to": "double", "onError": 0, "onNull": 0}}}} for code in RESOURCE_TYPES}}}]):
        available = row

    # Выкуп за текущий день (UTC): сколько единиц каждого ресурса выкупили
    # (все рыночные покупки + админ-выкуп, они записываются как market_purchase).
    bought_today: Dict[str, float] = {}
    _today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    async for tx in db.transactions.find(
        {"tx_type": "market_purchase", "created_at": {"$gte": _today_start}},
        {"_id": 0, "resource_type": 1, "resource_amount": 1},
    ):
        rt = tx.get("resource_type")
        if not rt:
            continue
        try:
            bought_today[rt] = bought_today.get(rt, 0.0) + float(tx.get("resource_amount", 0) or 0)
        except (TypeError, ValueError):
            continue

    # Build response: include all known resources for completeness, sorted by tier+name.
    result = []
    for code, meta in RESOURCE_TYPES.items():
        prod = round(produced.get(code, 0.0), 4)
        cons = round(consumed.get(code, 0.0), 4)
        load_pct = (cons / prod * 100.0) if prod > 0 else (100.0 if cons > 0 else 0.0)
        result.append({
            "code": code,
            "name_ru": meta.get("name_ru", code),
            "name_en": meta.get("name_en", code),
            "icon": meta.get("icon", ""),
            "tier": meta.get("tier", 1),
            "available": int(available.get(code, 0)),
            "produced": prod,
            "consumed": cons,
            "load_pct": round(load_pct, 1),
            "bought_today": int(bought_today.get(code, 0)),
        })
    # sort tier asc, then by produced desc so the most active resources surface first
    result.sort(key=lambda r: (r["tier"], -r["produced"], r["code"]))
    return {"resources": result, "businesses_count": len(bizs)}


@admin_router.post("/trigger-auto-collection")
async def admin_trigger_auto_collection(admin: User = Depends(get_admin_user)):
    """Manually trigger automatic income collection (for testing)"""
    try:
        await trigger_auto_collection_now()
        return {
            "status": "completed",
            "message": "Auto-collection triggered successfully",
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    except Exception as e:
        logger.error(f"Failed to trigger auto-collection: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to trigger auto-collection: {str(e)}")

@admin_router.get("/system-events")
async def admin_get_system_events(limit: int = 50, admin: User = Depends(get_admin_user)):
    """Get system events (auto-collections, etc.)"""
    events = await db.system_events.find({}, {"_id": 0}).sort("timestamp", -1).limit(limit).to_list(limit)
    return {"events": events, "total": len(events)}
