"""Cities and their maps."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from core.referral_qualification import purchase as referral_purchase
from core import atomic
from city_generator import calculate_plot_price_in_city, create_demo_cities
from api.access import get_current_user
from api.base import db, logger
from api.catalog import BUSINESS_TYPES, _insufficient_funds, _tat_live, debit_user_split, t
from api.marketplace import _notify_after_commit
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== CITIES ROUTES ====================

@api_router.get("/cities")
async def get_all_cities():
    """Get all cities with basic info for map view"""
    cities = await db.cities.find({}, {"_id": 0}).to_list(100)
    
    if not cities:
        # Seed demo cities if none exist
        demo_cities = create_demo_cities()
        for city in demo_cities:
            await db.cities.insert_one(city.copy())
        cities = demo_cities
    
    # Return lightweight version for list view
    result = []
    for city in cities:
        # Update stats from actual data
        owned_plots = await db.plots.count_documents({"city_id": city["id"], "owner": {"$ne": None}})
        total_businesses = await db.businesses.count_documents({"city_id": city["id"]})
        
        # Handle localized name - convert to string
        city_name = city.get("name", "Unknown")
        if isinstance(city_name, dict):
            city_name = city_name.get("ru") or city_name.get("en") or "Unknown"
        
        city_desc = city.get("description", "")
        if isinstance(city_desc, dict):
            city_desc = city_desc.get("ru") or city_desc.get("en") or ""
        
        result.append({
            "id": city["id"],
            "name": city_name,
            "description": city_desc,
            "style": city["style"],
            "base_price": city["base_price"],
            "grid_preview": city["grid"],  # For silhouette rendering
            "stats": {
                "total_plots": city["stats"]["total_plots"],
                "owned_plots": owned_plots,
                "total_businesses": total_businesses,
                "monthly_volume": city["stats"].get("monthly_volume", 0),
                "active_players": city["stats"].get("active_players", 0)
            }
        })
    
    return {"cities": result, "total": len(result)}

@api_router.get("/cities/{city_id}")
async def get_city(city_id: str):
    """Get full city data including grid"""
    city = await db.cities.find_one({"id": city_id}, {"_id": 0})
    
    if not city:
        raise HTTPException(status_code=404, detail="Город не найден")
    
    return city

@api_router.get("/cities/{city_id}/plots")
async def get_city_plots(city_id: str):
    """Get all plots for a specific city"""
    city = await db.cities.find_one({"id": city_id}, {"_id": 0})
    if not city:
        raise HTTPException(status_code=404, detail="Город не найден")
    
    # Get existing plots
    plots = await db.plots.find({"city_id": city_id}, {"_id": 0}).to_list(10000)
    plots_map = {f"{p['x']}_{p['y']}": p for p in plots}
    
    # Get businesses
    businesses = await db.businesses.find({"city_id": city_id}, {"_id": 0}).to_list(10000)
    business_map = {b["plot_id"]: b for b in businesses}
    
    # Generate full plot list from grid
    grid = city["grid"]
    result = []
    
    for y, row in enumerate(grid):
        for x, cell in enumerate(row):
            if cell == 1:  # Land cell
                plot_key = f"{x}_{y}"
                existing_plot = plots_map.get(plot_key)
                
                if existing_plot:
                    business = business_map.get(existing_plot.get("id"))
                    bt = BUSINESS_TYPES.get(business["business_type"]) if business else None
                    result.append({
                        "id": existing_plot["id"],
                        "x": x,
                        "y": y,
                        "city_id": city_id,
                        "owner": existing_plot.get("owner"),
                        "price": existing_plot.get("price", calculate_plot_price_in_city(city, x, y)),
                        "is_available": existing_plot.get("is_available", True),
                        "business_id": existing_plot.get("business_id"),
                        "business_type": business["business_type"] if business else None,
                        "business_icon": bt["icon"] if bt else None,
                        "business_level": business.get("level", 1) if business else None
                    })
                else:
                    # Plot doesn't exist yet in DB - create virtual entry
                    result.append({
                        "id": None,
                        "x": x,
                        "y": y,
                        "city_id": city_id,
                        "owner": None,
                        "price": calculate_plot_price_in_city(city, x, y),
                        "is_available": True,
                        "business_id": None,
                        "business_type": None,
                        "business_icon": None,
                        "business_level": None
                    })
    
    return {"plots": result, "total": len(result), "city": {"id": city_id, "name": city["name"], "style": city["style"]}}

@api_router.post("/cities/{city_id}/plots/{x}/{y}/buy")
async def buy_city_plot(city_id: str, x: int, y: int, current_user: User = Depends(get_current_user)):
    return await _purchase_cell(city_id, x, y, lambda store: _city_cell(store, city_id, x, y, current_user))


async def _purchase_cell(city_id, x, y, act):
    from core import wallet
    from pymongo.errors import DuplicateKeyError
    async def claim(store):
        await store.plot_cells.update_one({"_id":wallet.key("cell", city_id, x, y)},
            {"$inc":{"version":1},"$set":{"city":city_id,"x":x,"y":y}},upsert=True)
        return await act(store)
    try:
        return await atomic.run(db, claim)
    except DuplicateKeyError as exc:
        raise HTTPException(409, "plot_busy") from exc


async def _city_cell(db, city_id, x, y, current_user):
    city = await db.cities.find_one({"id": city_id}, {"_id": 0})
    if not city:
        raise HTTPException(status_code=404, detail="Город не найден")
    
    # Check if coordinates are valid (within grid and is land)
    grid = city["grid"]
    if y < 0 or y >= len(grid) or x < 0 or x >= len(grid[0]) or grid[y][x] != 1:
        raise HTTPException(status_code=400, detail="Неверные координаты участка")
    
    # Check if plot already owned
    existing_plot = await db.plots.find_one({"city_id": city_id, "x": x, "y": y})
    if existing_plot and (existing_plot.get("owner") or existing_plot.get("is_available") is False):
        raise HTTPException(status_code=400, detail="Участок уже куплен другим игроком")
    
    # Get user
    user = await db.users.find_one({"id": current_user.id})
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    # Check plot limit - 3 plots max for regular users, unlimited for admins and banks
    is_admin = user.get("is_admin", False) or user.get("role") == "ADMIN"
    is_bank = user.get("is_bank", False) or user.get("role") == "BANK"
    
    if not is_admin and not is_bank:
        user_plots = len(user.get("plots_owned", []))
        max_plots = 3  # Fixed limit of 3 plots for all regular users
        if user_plots >= max_plots:
            raise HTTPException(status_code=400, detail=t("max_plots_reached", user.get("language", "en")))
    
    # Calculate price
    price = calculate_plot_price_in_city(city, x, y)
    
    # Проверка: бонусный + доступный реальный баланс (без заморозки по контрактам)
    from core.balance import total_available_ton as _tat
    if (await _tat_live(user)) + 1e-9 < price:
        raise await _insufficient_funds(user, price)
    
    # Create or update plot
    plot_id = f"{city_id}_{x}_{y}"
    # Используем user.id как основной идентификатор
    user_id = user.get("id", str(user.get("_id")))
    
    plot_data = {
        "id": plot_id,
        "city_id": city_id,
        "x": x,
        "y": y,
        "price": price,
        "owner": user_id,
        "owner_username": user.get("username"),
        "owner_avatar": user.get("avatar"),
        "is_available": False,
        "purchased_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.plots.update_one(
        {"city_id": city_id, "x": x, "y": y},
        {"$set": plot_data},
        upsert=True
    )
    
    # Update user by id field.
    # F10 hardening: atomic compare-and-set — if two parallel plot-buy calls
    # both pass the balance check above, only one debit is applied. The other
    # gets 400.
    # Списание: сначала бонус, затем реальный (атомарно)
    upd = await debit_user_split({"id": user_id}, price, extra_update={"$push": {"plots_owned": plot_id}})
    if not upd.get("ok"):
        raise await _insufficient_funds(user, price)
    new_balance = upd.get("balance_ton", 0)

    # Record transaction in history
    import uuid as uuid_module
    history_tx = {
        "id": str(uuid_module.uuid4()),
        "user_id": user_id,
        "type": "land_purchase",
        **referral_purchase(upd, "city"),
        "amount": -price,
        "details": {
            "plot_id": plot_id,
            "city_id": city_id,
            "x": x,
            "y": y,
            "price": price
        },
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    import ledger
    await ledger.record(db,"land_sale",price,real_ton=upd["from_real"],user_id=user_id,ref=plot_id)
    await db.transactions.insert_one(history_tx)
    
    # B2B partner land-sale commission (credit the buyer's partner, if any)
    try:
        from b2b_partners import credit_land_sale
        await credit_land_sale(db, user_id, upd["from_real"], ref=plot_id)
    except Exception as _e:
        raise
    
    # In-app + telegram notification
    try:
        from core.notify import notify_user
        await _notify_after_commit(notify_user,
            db, user,
            title="Участок куплен",
            message=f"Вы приобрели участок ({x}, {y}) за {price:.2f} GRAM. Теперь можно построить бизнес.",
            type_key="land_purchase",
            priority="success",
            payload={"plot_id": plot_id, "city_id": city_id, "x": x, "y": y, "price": price},
            i18n_key="land_purchase",
            i18n_vars={"x": x, "y": y, "price": f"{price:.2f}"},
        )
    except Exception as _e:
        logger.warning(f"land_purchase notify failed: {_e}")
    
    return {"status": "success", "plot": plot_data, "new_balance": new_balance}

@api_router.post("/cities/{city_id}/plots/{x}/{y}/build")
async def build_business_in_city(city_id: str, x: int, y: int, request: dict, current_user: User = Depends(get_current_user)):
    return await atomic.run(db, lambda store: _build_city(store,city_id,x,y,request,current_user))


async def _build_city(db, city_id, x, y, request, current_user):
    business_type = request.get("business_type")
    
    if not business_type or business_type not in BUSINESS_TYPES:
        raise HTTPException(status_code=400, detail="Неверный тип бизнеса")
    
    bt = BUSINESS_TYPES[business_type]
    
    # Find the plot
    plot = await db.plots.find_one({"city_id": city_id, "x": x, "y": y})
    if not plot:
        raise HTTPException(status_code=404, detail="Участок не найден")
    
    # Get user
    user = await db.users.find_one({"id": current_user.id})
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    # Check ownership - use consistent user ID logic
    user_id = user.get("id", str(user.get("_id")))
    if plot.get("owner") != user_id:
        raise HTTPException(status_code=403, detail="You don't own this plot")
    
    # Check if business already exists
    if plot.get("business_id"):
        raise HTTPException(status_code=400, detail="Бизнес уже существует на этом участке")
    
    # Check balance (excluding frozen tender escrow)
    build_cost = bt["cost"]
    from core.balance import total_available_ton as _tat
    if (await _tat_live(user)) + 1e-9 < build_cost:
        raise await _insufficient_funds(user, build_cost)
    
    # Create business
    business_id = f"biz_{city_id}_{x}_{y}"
    business_data = {
        "id": business_id,
        "city_id": city_id,
        "plot_id": plot["id"],
        "plot_x": x,
        "plot_y": y,
        "business_type": business_type,
        "owner": user_id,  # Use consistent user ID
        "owner_username": user.get("username"),
        "level": 1,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "last_collection": datetime.now(timezone.utc).isoformat(),
        "total_income": 0,
        "status": "active"
    }
    
    await db.businesses.insert_one(business_data.copy())
    
    # Update plot
    await db.plots.update_one(
        {"city_id": city_id, "x": x, "y": y},
        {"$set": {"business_id": business_id, "business_type": business_type}}
    )
    
    # Update user — F10 atomic debit; roll back the business/plot on failure.
    _build_upd = await debit_user_split({"id": user_id}, build_cost, extra_update={"$push": {"businesses_owned": business_id}})
    if not _build_upd.get("ok"):
        await db.businesses.delete_one({"id": business_id})
        await db.plots.update_one(
            {"city_id": city_id, "x": x, "y": y},
            {"$unset": {"business_id": "", "business_type": ""}}
        )
        raise await _insufficient_funds(user, build_cost)
    
    await db.transactions.insert_one({"id":str(uuid.uuid4()), "user_id":user_id,"type":"business_build",
        "business_id":business_id,"status":"completed","created_at":datetime.now(timezone.utc).isoformat(),
        "amount_ton":build_cost, "from_real":_build_upd["from_real"], "from_bonus":_build_upd["from_bonus"]})

    try:
        from core.notify import notify_user
        await _notify_after_commit(notify_user,
            db, user,
            title="Бизнес построен",
            message=f"Вы построили «{bt.get('name', business_type)}» на участке ({x}, {y}). Бизнес начнёт приносить доход.",
            type_key="business_build",
            priority="success",
            payload={"business_id": business_id, "business_type": business_type, "x": x, "y": y, "city_id": city_id},
            i18n_key="business_build",
            i18n_vars={"name": bt.get('name', business_type), "x": x, "y": y},
        )
    except Exception as _e:
        logger.warning(f"business_build notify failed: {_e}")
    
    return {
        "status": "success", 
        "business": {
            "id": business_id,
            "type": business_type,
            "icon": bt["icon"],
            "name": bt["name"]
        },
        "new_balance": user.get("balance_ton", 0) - build_cost
    }
