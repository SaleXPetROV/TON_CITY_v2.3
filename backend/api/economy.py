"""Economy v2 routes: tax, NPC market, warehouse, chain status, income collection."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends, Query, Request

from ton_integration import ton_client, validate_ton_address
from business_config import (
    RESOURCE_TYPES, BUSINESSES, PATRON_TAX_RATE, TIER_TAXES, BUSINESS_LEVELS, NPC_PRICE_FLOOR, MONOPOLY_THRESHOLD,
    UPGRADE_COST_MULTIPLIER, get_business_full_stats, get_patron_effect, NPC_PRICE_CEILING, WAREHOUSE_CONFIG,
    get_estimated_daily_income, TURNOVER_TAX_RATE,
)
from game_systems import NPCMarketSystem
from api.access import get_current_user
from api.base import db, logger, to_user_friendly
from api.models import User
from core.overload import outside
from security_middleware import limiter

api_router = APIRouter(prefix="/api")


# ==================== V2.0 ECONOMIC ENDPOINTS ====================

@api_router.get("/economy/config")
async def get_economy_config():
    """Get full economy configuration for frontend.

    ТЗ M10: only sinks that really work are published. The warehouse spoilage is the live rule of
    warehouse_spoilage.py (admin «Порча склада»), not the old MIDNIGHT_DECAY_RATE constant;
    there is no daily maintenance charge in the game, so no maintenance table is published."""
    import warehouse_spoilage as _ws
    _spoil = await _ws.get_settings(db)
    return {
        "businesses": {
            biz_type: {
                "name": config.get("name", {}),
                "tier": config.get("tier", 1),
                "produces": config.get("produces"),
                "consumes": config.get("consumes", {}),
                "icon": config.get("icon", "🏢"),
                "description": config.get("description", {}),
                "base_cost_ton": config.get("base_cost_ton", 5),
                "is_patron": config.get("is_patron", False),
                "patron_type": config.get("patron_type"),
            }
            for biz_type, config in BUSINESSES.items()
        },
        "resources": RESOURCE_TYPES,
        "resource_types": RESOURCE_TYPES,
        "tier_taxes": TIER_TAXES,
        "turnover_tax": TURNOVER_TAX_RATE,
        "patron_tax": PATRON_TAX_RATE,
        "warehouse": WAREHOUSE_CONFIG,
        "midnight_decay_rate": round(float(_spoil["in_pct"]) / 100.0, 6),
        "warehouse_spoilage": {k: _spoil[k] for k in ("enabled", "in_pct", "over_pct", "min_units",
                                                      "hour_msk", "minute_msk")},
        "npc_price_floor": NPC_PRICE_FLOOR,
        "npc_price_ceiling": NPC_PRICE_CEILING,
        "monopoly_threshold": MONOPOLY_THRESHOLD,
    }


@api_router.get("/economy/business-levels/{business_type}")
async def get_business_levels(business_type: str, lang: str = "ru"):
    """Get production/consumption data for all 10 levels of a business"""
    if business_type not in BUSINESSES:
        raise HTTPException(status_code=404, detail="Business type not found")
    
    config = BUSINESSES[business_type]
    levels_data = BUSINESS_LEVELS.get(business_type, {})
    
    result = {
        "business_type": business_type,
        "name": config.get("name", {}).get(lang, config.get("name", {}).get("en", business_type)),
        "tier": config.get("tier", 1),
        "produces": config.get("produces"),
        "consumes": config.get("consumes", {}),
        "icon": config.get("icon"),
        "levels": {}
    }
    
    for level in range(1, 11):
        stats = get_business_full_stats(business_type, level)
        if stats:
            result["levels"][level] = stats
    
    return result


@api_router.get("/economy/market-prices")
async def get_market_prices():
    """Get current market prices for all resources"""
    prices_doc = await db.market_prices.find_one({"type": "current"})
    if prices_doc:
        return {
            "prices": prices_doc.get("prices", {}),
            "updated_at": prices_doc.get("updated_at"),
        }
    
    # Return base prices if no market data
    base_prices = {r: d["base_price"] for r, d in RESOURCE_TYPES.items()}
    return {"prices": base_prices, "updated_at": None}


@api_router.get("/economy/snapshots")
async def get_economy_snapshots(limit: int = 24):
    """Get recent economic tick snapshots"""
    snapshots = await db.economic_snapshots.find(
        {"type": "tick_snapshot"},
        {"_id": 0}
    ).sort("timestamp", -1).limit(limit).to_list(length=limit)
    return {"snapshots": snapshots}


@api_router.get("/economy/my-resources")
async def get_my_resources(current_user: User = Depends(get_current_user)):
    """Get player's resource inventory"""
    user = await db.users.find_one(
        {"id": current_user.id},
        {"_id": 0}
    )
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    resources = user.get("resources", {})
    balance = user.get("balance_ton", 0)
    
    # Enrich with resource metadata
    enriched = {}
    for resource_type, amount in resources.items():
        meta = RESOURCE_TYPES.get(resource_type, {})
        floored = int(amount)
        if floored <= 0:
            continue
        enriched[resource_type] = {
            "amount": floored,  # floor: only whole units shown to user
            "name_ru": meta.get("name_ru", resource_type),
            "name_en": meta.get("name_en", resource_type),
            "icon": meta.get("icon", "📦"),
            "tier": meta.get("tier", 0),
        }
    
    return {
        "resources": enriched,
        "balance_ton": balance,
        "total_income": user.get("total_income", 0),
    }


@api_router.post("/economy/trade", include_in_schema=False)
async def trade_resource(current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="LEGACY_TRADE_DISABLED")


@api_router.get("/economy/npc-status")
async def get_npc_status():
    """Get NPC intervention status and current market health"""
    prices_doc = await db.market_prices.find_one({"type": "current"})
    market_prices = prices_doc.get("prices", {}) if prices_doc else {}
    
    if not market_prices:
        market_prices = {r: d["base_price"] for r, d in RESOURCE_TYPES.items()}
    
    interventions = []
    for resource, price in market_prices.items():
        intervention = NPCMarketSystem.check_price_intervention(resource, price)
        if intervention:
            interventions.append(intervention)
    
    return {
        "market_prices": market_prices,
        "active_interventions": interventions,
        "price_floor": NPC_PRICE_FLOOR,
        "price_ceiling": NPC_PRICE_CEILING,
    }


async def get_income_table(lang: str = "en"):
    """Get income table for all 21 businesses at all 10 levels (V2.0)
    Uses ESTIMATED_DAILY_INCOME for guaranteed profitable display.
    Tier 1 < Tier 2 < Tier 3 guaranteed.
    """
    result = {}
    
    for biz_type, config in BUSINESSES.items():
        name_dict = config.get("name", {})
        biz_name = name_dict.get(lang, name_dict.get("en", biz_type))
        produces = config.get("produces", "")
        tier = config.get("tier", 1)
        tax_rate = TIER_TAXES.get(tier, 0.15)
        
        # Patronage info
        patron_type = config.get("patron_type")
        patron_effect = get_patron_effect(patron_type, 5) if patron_type else None
        
        result[biz_type] = {
            "name": biz_name,
            "icon": config.get("icon", "🏢"),
            "tier": tier,
            "produces": produces,
            "consumes": list(config.get("consumes", {}).keys()),
            "cost": config.get("base_cost_ton", 5),
            "is_patron": config.get("is_patron", False),
            "patron_type": patron_type,
            "patron_effect": patron_effect,
            "levels": {}
        }
        
        for level in range(1, 11):
            stats = get_business_full_stats(biz_type, level)
            if not stats:
                continue
            
            production = stats["production"]["raw"]
            consumption_total = stats["consumption"]["total"]
            consumption_breakdown = stats["consumption"]["breakdown"]
            maintenance = stats["costs"]["maintenance_daily_ton"]
            
            # Use estimated daily income (guaranteed profitable)
            net_daily = get_estimated_daily_income(biz_type, level)
            
            # Reverse-calculate gross and tax from net
            daily_gross = round(net_daily / (1 - tax_rate) + maintenance, 4)
            daily_tax = round(daily_gross * tax_rate, 4)
            monthly = round(net_daily * 30, 2)
            
            # ROI
            build_cost = config.get("base_cost_ton", 5) * (UPGRADE_COST_MULTIPLIER ** (level - 1))
            roi_days = round(build_cost / net_daily, 1) if net_daily > 0 else 999
            
            result[biz_type]["levels"][f"L{level}"] = {
                "level": level,
                "production": production,
                "consumption_total": consumption_total,
                "consumption_breakdown": consumption_breakdown,
                "gross_daily_ton": round(daily_gross, 4),
                "tax_daily_ton": round(daily_tax, 4),
                "maintenance_daily_ton": maintenance,
                "net_daily_ton": round(net_daily, 4),
                "monthly_ton": monthly,
                "roi_days": roi_days,
                "upgrade_cost": stats["costs"]["upgrade"],
                "storage_capacity": stats["storage_capacity"],
                "daily_wear_pct": round(stats["daily_wear"] * 100, 2),
            }
    
    return {"income_table": result}

@api_router.get("/stats/income-table")
async def get_income_table_endpoint(lang: str = "en"):
    """Get income table for all 21 businesses at all 10 levels (V2.0)"""
    return await get_income_table(lang)

# (leaderboard moved to routes/leaderboard.py)


@api_router.get("/wallet-settings/public")
async def get_public_wallet_settings():
    """Get public wallet settings (receiver address for deposits)"""
    settings = await db.game_settings.find_one({"type": "ton_wallet"}, {"_id": 0})
    if not settings:
        return {
            "network": "mainnet",
            "receiver_address": "",
            "configured": False
        }
    from core.deposits import network_of
    stored_raw = settings.get("receiver_address", "") or ""
    display = to_user_friendly(stored_raw) or stored_raw
    return {
        "network": network_of(settings),
        "receiver_address": display,
        "receiver_address_raw": stored_raw,
        "configured": bool(stored_raw)
    }

# ==================== TON BLOCKCHAIN ROUTES ====================

@api_router.get("/ton/balance/{address}")
@limiter.limit("30/minute")
async def get_ton_balance(address: str, request: Request):
    """Get TON balance for an address"""
    if not validate_ton_address(address):
        raise HTTPException(status_code=400, detail="Invalid GRAM address")
    
    try:
        async with outside():
            balance = await ton_client.get_balance(address)
        return {
            "address": address,
            "balance_ton": balance,
            "balance_nano": int(balance * 1e9)
        }
    except Exception as e:
        logger.error(f"Failed to get balance: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch balance")

@api_router.post("/ton/verify-transaction")
async def verify_ton_transaction(
    tx_hash: str,
    expected_amount: float,
    to_address: str,
    current_user: User = Depends(get_current_user)
):
    """Verify a TON transaction on blockchain"""
    try:
        async with outside():
            is_valid = await ton_client.verify_transaction(tx_hash, expected_amount, to_address)

        if not is_valid:
            raise HTTPException(status_code=400, detail="Transaction verification failed")
        
        return {
            "valid": True,
            "tx_hash": tx_hash,
            "amount": expected_amount,
            "to_address": to_address,
            "verified_at": datetime.now(timezone.utc).isoformat()
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Transaction verification error: {e}")
        raise HTTPException(status_code=500, detail="Verification failed")

@api_router.get("/ton/transaction-history/{address}")
@limiter.limit("30/minute")
async def get_ton_transaction_history(address: str, request: Request, limit: int = Query(10, ge=1, le=50)):
    """Get transaction history for TON address"""
    if not validate_ton_address(address):
        raise HTTPException(status_code=400, detail="Invalid GRAM address")

    try:
        async with outside():
            history = await ton_client.get_transaction_history(address, limit)
        return {"address": address, "transactions": history or []}
    except Exception as e:
        logger.error(f"Failed to get transaction history: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch history")

# ==================== INCOME COLLECTION ROUTES ====================

@api_router.post("/income/collect-all", include_in_schema=False)
async def collect_all_income(current_user: User = Depends(get_current_user)):  # noqa: F811
    raise HTTPException(status_code=410, detail="LEGACY_INCOME_DISABLED")

@api_router.get("/income/pending", include_in_schema=False)
async def get_pending_income(current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="LEGACY_INCOME_DISABLED")
