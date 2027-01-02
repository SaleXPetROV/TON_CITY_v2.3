"""Open data: recommendations, maintenance status, taxes, the financial model."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from business_config import BUSINESSES, BUSINESS_LEVELS, get_consumption_breakdown, ESTIMATED_DAILY_INCOME
from business_model import (
    BUSINESS_TIERS, LEVEL_MULTIPLIERS, get_all_levels_info, TIER_NAMES, get_business_tier, BUSINESS_NAMES_RU,
)
from api.access import get_current_user
from api.base import db
from api.models import User

api_router = APIRouter(prefix="/api")
public_router = APIRouter(prefix="/api/public")


# ==================== BUSINESS RECOMMENDATION API ====================

@api_router.get("/recommendations/build")
async def get_build_recommendations(current_user: User = Depends(get_current_user)):
    """Analyze the map and recommend the most demanded business to build.
    Based on supply/demand analysis of existing businesses on the map."""
    
    # Count existing businesses by type
    pipeline = [
        {"$group": {"_id": "$business_type", "count": {"$sum": 1}}}
    ]
    biz_counts_raw = await db.businesses.aggregate(pipeline).to_list(100)
    biz_counts = {item["_id"]: item["count"] for item in biz_counts_raw if item["_id"]}
    
    # Analyze supply/demand for each resource
    resource_supply = {}  # How much is produced
    resource_demand = {}  # How much is consumed
    
    for biz_type, config in BUSINESSES.items():
        count = biz_counts.get(biz_type, 0)
        if count == 0:
            continue
        
        produces = config.get("produces", "")
        
        # Base production at level 1
        base_prod = BUSINESS_LEVELS.get(biz_type, {}).get("production", {}).get(1, 0)
        resource_supply[produces] = resource_supply.get(produces, 0) + base_prod * count
        
        # Consumption
        for res_name, amount in get_consumption_breakdown(biz_type, 1).items():
            resource_demand[res_name] = resource_demand.get(res_name, 0) + amount * count

    # Find deficits (demand > supply)
    deficits = {}
    for resource in set(list(resource_supply.keys()) + list(resource_demand.keys())):
        supply = resource_supply.get(resource, 0)
        demand = resource_demand.get(resource, 0)
        deficit = demand - supply
        if deficit > 0:
            deficits[resource] = deficit
    
    # Recommend businesses that produce deficit resources
    recommendations = []
    for biz_type, config in BUSINESSES.items():
        produces = config.get("produces", "")
        tier = config.get("tier", 1)
        existing = biz_counts.get(biz_type, 0)
        
        score = 0
        reason = ""
        
        if produces in deficits:
            score = deficits[produces] * (1 + tier * 0.5)
            reason = f"Дефицит {produces}: спрос превышает предложение"
        elif existing == 0:
            score = 50 * tier
            reason = "Нет ни одного на карте"
        else:
            score = max(0, 10 - existing) * tier
            reason = f"Мало на карте ({existing} шт.)"
        
        if score > 0:
            name_ru = config.get("name", {}).get("ru", biz_type)
            income_l1 = ESTIMATED_DAILY_INCOME.get(biz_type, {}).get(1, 0)
            recommendations.append({
                "business_type": biz_type,
                "name": name_ru,
                "icon": config.get("icon", ""),
                "tier": tier,
                "score": round(score, 1),
                "reason": reason,
                "cost_ton": config.get("base_cost_ton", 0),
                "estimated_daily_income": income_l1,
                "existing_count": existing,
            })
    
    recommendations.sort(key=lambda x: x["score"], reverse=True)
    
    return {
        "recommendations": recommendations[:5],
        "total_businesses_on_map": sum(biz_counts.values()),
        "deficits": deficits,
    }

# Public endpoint for users to check maintenance
@api_router.get("/maintenance-status")
async def get_public_maintenance_status():
    """Get maintenance status for users"""
    maintenance = await db.admin_stats.find_one({"type": "maintenance"}, {"_id": 0})
    if not maintenance:
        return {"enabled": False}
    
    enabled = maintenance.get("enabled", False)
    scheduled_at = maintenance.get("scheduled_at")
    started_at = maintenance.get("started_at")
    
    # Check if scheduled maintenance should start
    if enabled and scheduled_at and not started_at:
        try:
            scheduled_time = datetime.fromisoformat(scheduled_at.replace('Z', '+00:00'))
            if datetime.now(timezone.utc) >= scheduled_time:
                # Auto-start scheduled maintenance
                await db.admin_stats.update_one(
                    {"type": "maintenance"},
                    {"$set": {"started_at": datetime.now(timezone.utc).isoformat()}}
                )
                return {"enabled": True, "scheduled_at": scheduled_at, "started_at": datetime.now(timezone.utc).isoformat()}
            else:
                return {"enabled": False, "scheduled_at": scheduled_at}
        except Exception:
            pass
    
    return {
        "enabled": enabled and started_at is not None,
        "scheduled_at": scheduled_at,
        "started_at": started_at,
        "message": maintenance.get("message", "Технические работы")
    }


# ==================== PUBLIC TAX SETTINGS ====================

@public_router.get("/miniapp-link")
async def public_miniapp_link():
    """The Mini App address (https://t.me/<bot>[/<app>]). TonConnect returns the player there after a wallet confirms
    a connect / a payment inside Telegram (twaReturnUrl must be a t.me link, not the website)."""
    try:
        from core.ref_links import miniapp_base
        return {"miniapp_link": await miniapp_base(db)}
    except Exception:
        return {"miniapp_link": ""}


@public_router.get("/tax-settings")
async def get_public_tax_settings():
    """Получить публичные настройки налогов"""
    settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    if not settings:
        return {
            "small_business_tax": 5,
            "medium_business_tax": 8,
            "large_business_tax": 10,
            "land_business_sale_tax": 10
        }
    return {
        "small_business_tax": settings.get("small_business_tax", 5),
        "medium_business_tax": settings.get("medium_business_tax", 8),
        "large_business_tax": settings.get("large_business_tax", 10),
        "land_business_sale_tax": settings.get("land_business_sale_tax", 10)
    }

# ==================== BUSINESS FINANCIAL MODEL (PUBLIC) ====================

@public_router.get("/business/financial-model")
async def get_business_financial_model():
    """Получить полную финансовую модель всех бизнесов"""
    result = {
        "businesses": {},
        "tier_names": TIER_NAMES,
        "level_multipliers": LEVEL_MULTIPLIERS
    }
    
    for business_type, tier in BUSINESS_TIERS.items():
        result["businesses"][business_type] = {
            "name_ru": BUSINESS_NAMES_RU.get(business_type, business_type),
            "tier": tier,
            "tier_name": TIER_NAMES.get(tier, ""),
            "levels": get_all_levels_info(business_type)
        }
    
    return result

@public_router.get("/business/financial-model/{business_type}")
async def get_business_model_by_type(business_type: str):
    """Получить финансовую модель конкретного бизнеса"""
    if business_type not in BUSINESS_TIERS:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    
    tier = get_business_tier(business_type)
    
    return {
        "business_type": business_type,
        "name_ru": BUSINESS_NAMES_RU.get(business_type, business_type),
        "tier": tier,
        "tier_name": TIER_NAMES.get(tier, ""),
        "levels": get_all_levels_info(business_type)
    }
