"""Building, upgrading and demolishing a business."""
from typing import Optional, Any, Dict
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from core import public_catalog
from business_config import BUSINESSES
from core.helpers import owner_key
from api.access import get_current_user
from api.base import db, logger
from api.catalog import (
    BUSINESS_TYPES, DEMOLISH_COST, LEVEL_CONFIG, RESOURCE_PRICES, _insufficient_funds, calculate_business_income,
    debit_user_split, t,
)
from api.models import BuildBusinessRequest, Business, Transaction, User

api_router = APIRouter(prefix="/api")


# ==================== BUSINESS ROUTES ====================

@api_router.get("/businesses/types")
async def get_business_types(lang: str = "ru"):
    """Get all available business types from the new system"""
    result = {}
    for key, bt in BUSINESSES.items():
        # Get localized name
        name = bt.get("name", {})
        if isinstance(name, dict):
            name_str = name.get(lang) or name.get("ru") or name.get("en") or key
        else:
            name_str = str(name)
        
        result[key] = {
            "name": name_str,
            "tier": bt.get("tier", 1),
            "icon": bt.get("icon", "🏢"),
            "produces": bt.get("produces"),
            "consumes": bt.get("consumes", []),
            "base_production": bt.get("base_production", 0),
            "base_income": bt.get("base_income", 0),
            "base_cost_ton": bt.get("base_cost_ton", 10),
            "daily_wear": bt.get("daily_wear", 0.03),
            "description": bt.get("description", {}).get(lang) or bt.get("description", {}).get("ru") or "",
            "is_patron": bt.get("is_patron", False),
            "patron_type": bt.get("patron_type"),
        }
    return {"business_types": result}

@api_router.get("/businesses")
async def get_all_businesses(limit: int = public_catalog.DEFAULT_LIMIT, cursor: Optional[str] = None,
                             owner: Optional[str] = None, business_type: Optional[str] = None):
    """Businesses of the map — one page (ТЗ M19): ≤ 1000 rows, next page by `next_cursor`, public fields only
    (no storage, money, device or operation fields). Filters: owner, business_type (indexed)."""
    await public_catalog.ensure_indexes(db)
    limit = public_catalog.page_limit(limit)
    # Trial Centers are virtual (no plot) and must never appear in the global map/business list.
    flt: Dict[str, Any] = {"is_trial": {"$ne": True}}
    if owner:
        flt["owner"] = str(owner)
    if business_type:
        flt["business_type"] = str(business_type)

    async def load():
        businesses, nxt = await public_catalog.page(db, "businesses", flt, public_catalog.BUSINESS_PROJECTION, limit, cursor)
        plot_ids = [b.get("plot_id") for b in businesses if b.get("plot_id")]
        plots_map = {p["id"]: p async for p in db.plots.find(
            {"id": {"$in": plot_ids}}, public_catalog.PLOT_OF_BUSINESS_PROJECTION)} if plot_ids else {}
        result = []
        for b in businesses:
            plot = plots_map.get(b.get("plot_id"))
            bt = BUSINESS_TYPES.get(b.get("business_type"), {})
            zone = plot.get("zone", "outskirts") if plot else "outskirts"
            result.append({
                "id": b["id"],
                "plot_id": b.get("plot_id"),
                "owner": b.get("owner"),
                "business_type": b.get("business_type"),
                "business_name": bt.get("name", {}).get("en", "Unknown"),
                "business_icon": bt.get("icon", "❓"),
                "level": b.get("level", 1),
                "xp": b.get("xp", 0),
                "income": calculate_business_income(b.get("business_type"), b.get("level", 1), zone,
                                                    len(b.get("connected_businesses") or [])),
                "connected_businesses": b.get("connected_businesses") or [],
                "is_active": b.get("is_active", True),
                "building_progress": b.get("building_progress", 100),
                "x": plot.get("x", 0) if plot else 0,
                "y": plot.get("y", 0) if plot else 0,
                "zone": zone,
            })
        return {"businesses": result, "limit": limit, "next_cursor": nxt}

    if owner:                                  # a player's own view: always fresh
        return await load()
    key = repr(("businesses", limit, cursor, business_type))
    return await public_catalog.cached(db, key, load)

@api_router.post("/businesses/build")
async def build_business(request: BuildBusinessRequest, current_user: User = Depends(get_current_user)):
    """Build business using internal balance"""
    lang = current_user.language
    
    plot = await db.plots.find_one({"id": request.plot_id}, {"_id": 0})
    if not plot or plot.get("owner") != current_user.wallet_address:
        raise HTTPException(status_code=404, detail="Plot not found or not owned")
    
    if plot.get("business_id"):
        raise HTTPException(status_code=400, detail="Plot already has a business")
    
    if request.business_type not in BUSINESS_TYPES:
        raise HTTPException(status_code=400, detail="Неверный тип бизнеса")
    
    bt = BUSINESS_TYPES[request.business_type]
    zone = plot.get("zone", "outskirts")
    
    # Check zone restrictions
    if zone not in bt.get("allowed_zones", []):
        raise HTTPException(status_code=400, detail=t("invalid_zone", lang))
    
    # Check per-player limits
    user_biz_count = await db.businesses.count_documents({
        "owner": owner_key(current_user),
        "business_type": request.business_type
    })
    if user_biz_count >= bt.get("max_per_player", 999):
        raise HTTPException(status_code=400, detail="Maximum businesses of this type reached")
    
    # Check global limits
    if "max_total" in bt:
        total_count = await db.businesses.count_documents({"business_type": request.business_type})
        if total_count >= bt["max_total"]:
            raise HTTPException(status_code=400, detail="Maximum total businesses of this type reached")
    
    # Calculate costs
    materials_cost = bt["materials_required"] * RESOURCE_PRICES.get("materials", 0.005)
    total_cost = bt["cost"] + materials_cost
    
    # Check balance (bonus + real)
    _u_bd = await db.users.find_one({"id": current_user.id}, {"_id": 0, "bonus_balance": 1, "balance_ton": 1})
    _avail = float((_u_bd or {}).get("bonus_balance", 0) or 0) + float((_u_bd or {}).get("balance_ton", 0) or 0)
    if _avail < total_cost:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient balance. Need {total_cost} GRAM, have {_avail} GRAM"
        )
    
    # Deduct from internal balance — bonus funds first, then real balance.
    _deb = await debit_user_split({"id": current_user.id}, total_cost)
    if not _deb.get("ok"):
        raise HTTPException(status_code=400, detail="Недостаточно средств")
    
    # Create business
    business = Business(
        plot_id=request.plot_id,
        owner=current_user.wallet_address,
        business_type=request.business_type,
        level=1,
        building_progress=100,  # Instant build for now
        is_active=True,
        last_collection=datetime.now(timezone.utc).isoformat()
    )
    business_dict = business.model_dump()
    business_dict['created_at'] = business_dict['created_at'].isoformat()
    business_dict['last_collection'] = business_dict['last_collection']
    await db.businesses.insert_one(business_dict.copy())
    
    # Update plot
    await db.plots.update_one(
        {"id": request.plot_id},
        {"$set": {"business_id": business.id}}
    )
    
    # Update user
    await db.users.update_one(
        {"id": current_user.id},
        {"$push": {"businesses_owned": business.id},
         # Buying a real business with real funds marks the user as an active
         # investor (spec §P2P). Trial Center does NOT set this flag.
         "$set": {"is_active_investor": True}}
    )
    
    # Record transaction
    tx = Transaction(
        tx_type="build_business",
        from_address=current_user.wallet_address,
        to_address="construction_pool",
        amount_ton=total_cost,
        plot_id=request.plot_id,
        status="completed"
    )
    tx_dict = tx.model_dump()
    tx_dict['created_at'] = tx_dict['created_at'].isoformat()
    tx_dict.update(user_id=current_user.id, business_id=business.id, type="business_build",
                   from_real=_deb["from_real"], from_bonus=_deb["from_bonus"])
    await db.transactions.insert_one(tx_dict.copy())
    
    # Record admin income
    await db.admin_stats.update_one(
        {"type": "treasury"},
        {
            "$inc": {
                "building_sales_income": total_cost,
                "total_buildings_sold": 1
            }
        },
        upsert=True
    )
    try:
        import ledger as _ledger
        await _ledger.record(db, "business_build", total_cost, real_ton=(_deb or {}).get("from_real"), user_id=current_user.id, ref=request.plot_id, operation_id=business.id)
    except Exception:
        pass
    
    logger.info(f"Business {request.business_type} built by {current_user.wallet_address} for {total_cost} GRAM")
    
    return {
        "success": True,
        "business_id": business.id,
        "business_type": request.business_type,
        "amount_paid": total_cost,
        "new_balance": current_user.balance_ton - total_cost,
        "message": f"{bt['name']['en']} built successfully!"
    }

@api_router.post("/businesses/confirm-build", include_in_schema=False)
async def confirm_business_build(current_user: User = Depends(get_current_user)):
    raise HTTPException(410, "UNVERIFIED_BUILD_CONFIRMATION_DISABLED")


@api_router.post("/businesses/demolish/{business_id}")
async def demolish_business(business_id: str, current_user: User = Depends(get_current_user)):
    """Demolish business for 5% of its cost"""
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    
    if business["owner"] != current_user.wallet_address:
        raise HTTPException(status_code=403, detail="Not your business")
    if int(business.get("level", 1) or 0) == 0:
        raise HTTPException(status_code=403, detail="Бизнес нулевого уровня нельзя снести. Прокачайте его до 1 уровня.")
    
    # Calculate demolish cost (5% of total investment)
    business_config = BUSINESS_TYPES.get(business["business_type"], {})
    base_cost = business_config.get("cost", 0)
    level = business.get("level", 1)
    
    # Calculate total investment
    total_investment = base_cost
    for lvl in range(2, level + 1):
        upgrade_cost = LEVEL_CONFIG.get(lvl, {}).get("upgrade_cost", 0)
        total_investment += upgrade_cost
    
    demolish_cost = total_investment * DEMOLISH_COST  # 5%
    
    # Check balance
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    # Списание: бонус → реальный (атомарно)
    _demo_upd = await debit_user_split({"id": current_user.id}, demolish_cost)
    if not _demo_upd.get("ok"):
        raise await _insufficient_funds(user, demolish_cost)
    
    # Remove business from plot
    plot = await db.plots.find_one({"business_id": business_id}, {"_id": 0})
    if plot:
        await db.plots.update_one(
            {"id": plot["id"]},
            {"$set": {"business_id": None}}
        )
    
    # Delete business
    await db.businesses.delete_one({"id": business_id})
    
    # Remove from user's businesses list
    await db.users.update_one(
        {"id": current_user.id},
        {"$pull": {"businesses_owned": business_id}}
    )
    
    # Add to treasury
    await db.admin_stats.update_one(
        {"type": "treasury"},
        {"$inc": {"demolish_fees": demolish_cost, "total_income": demolish_cost}},
        upsert=True
    )
    try:
        import ledger as _ledger
        await _ledger.record(db, "demolish", demolish_cost, real_ton=_demo_upd.get("from_real"), user_id=current_user.id, ref=business_id)
    except Exception:
        pass
    
    # Record transaction
    tx = Transaction(
        tx_type="demolish_business",
        from_address=current_user.wallet_address,
        to_address="treasury",
        amount_ton=demolish_cost,
        commission=0,
        metadata={"business_id": business_id, "business_type": business["business_type"], "level": level}
    )
    tx_dict = tx.model_dump()
    tx_dict['created_at'] = tx_dict['created_at'].isoformat()
    await db.transactions.insert_one(tx_dict)
    
    logger.info(f"Business demolished: {business_id} by {current_user.wallet_address} for {demolish_cost} GRAM")
    
    return {
        "status": "demolished",
        "business_id": business_id,
        "demolish_cost": demolish_cost,
        "plot_freed": bool(plot)
    }

async def connect_businesses(business_id: str, business_type: str, x: int, y: int):
    """Connect business with nearby compatible businesses"""
    bt = BUSINESS_TYPES.get(business_type, {})
    requires = bt.get("requires")
    produces = bt.get("produces")
    
    # Find nearby businesses (within 5 tiles)
    nearby_plots = await db.plots.find({
        "business_id": {"$exists": True, "$ne": None},
        "x": {"$gte": x - 5, "$lte": x + 5},
        "y": {"$gte": y - 5, "$lte": y + 5}
    }, {"_id": 0}).to_list(100)
    
    connections = []
    for plot in nearby_plots:
        if plot.get("business_id") == business_id:
            continue
        
        nearby_business = await db.businesses.find_one({"id": plot["business_id"]}, {"_id": 0})
        if not nearby_business:
            continue

        nearby_bt = BUSINESS_TYPES.get(nearby_business["business_type"], {})

        if requires and nearby_bt.get("produces") == requires:
            connections.append(nearby_business["id"])
            await db.businesses.update_one(
                {"id": nearby_business["id"]},
                {"$addToSet": {"connected_businesses": business_id}}
            )

        if produces and nearby_bt.get("requires") == produces:
            connections.append(nearby_business["id"])
            await db.businesses.update_one(
                {"id": nearby_business["id"]},
                {"$addToSet": {"connected_businesses": business_id}}
            )
    
    if connections:
        await db.businesses.update_one(
            {"id": business_id},
            {"$set": {"connected_businesses": connections}}
        )

@api_router.post("/businesses/collect/{business_id}", include_in_schema=False)
async def collect_income(business_id: str, current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="LEGACY_COLLECTION_DISABLED")
