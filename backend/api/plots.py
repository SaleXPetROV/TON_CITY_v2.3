"""Plots: the older purchase routes."""
from typing import Optional, Any, Dict
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from core.referral_qualification import purchase as referral_purchase
from core import public_catalog
from core.helpers import owner_key
from api.access import get_current_user
from api.base import db, logger
from api.catalog import (
    BUSINESS_TYPES, ZONES, _insufficient_funds, _tat_live, calculate_plot_price, debit_user_split, t,
)
from api.cities import _purchase_cell
from api.marketplace import _notify_after_commit
from api.models import Plot, PurchasePlotRequest, Transaction, User

api_router = APIRouter(prefix="/api")


# ==================== PLOTS ROUTES (Legacy) ====================

@api_router.get("/plots")
async def get_all_plots(limit: int = public_catalog.DEFAULT_LIMIT, cursor: Optional[str] = None,
                        owner: Optional[str] = None, zone: Optional[str] = None,
                        x_min: Optional[int] = None, x_max: Optional[int] = None,
                        y_min: Optional[int] = None, y_max: Optional[int] = None):
    """Plots with ownership info — one page (ТЗ M19): ≤ 1000 rows, next page by `next_cursor`, filters on indexed
    fields (owner, zone, a window of the map x/y), only public fields."""
    await public_catalog.ensure_indexes(db)
    limit = public_catalog.page_limit(limit)
    flt: Dict[str, Any] = {}
    if owner:
        flt["owner"] = str(owner)
    if zone:
        flt["zone"] = str(zone)
    for axis, lo, hi in (("x", x_min, x_max), ("y", y_min, y_max)):
        rng = {k: int(v) for k, v in (("$gte", lo), ("$lte", hi)) if v is not None}
        if rng:
            flt[axis] = rng

    async def load():
        plots, nxt = await public_catalog.page(db, "plots", flt, public_catalog.PLOT_PROJECTION, limit, cursor)
        ids = [p["id"] for p in plots]
        business_map = {b["plot_id"]: b async for b in db.businesses.find(
            {"plot_id": {"$in": ids}}, {"_id": 0, "plot_id": 1, "business_type": 1, "level": 1})} if ids else {}
        result = []
        for plot in plots:
            business = business_map.get(plot["id"])
            bt = BUSINESS_TYPES.get(business.get("business_type")) if business else None
            result.append({
                "id": plot["id"],
                "x": plot.get("x"),
                "y": plot.get("y"),
                "zone": plot.get("zone", "outskirts"),
                "owner": plot.get("owner"),
                "price": plot.get("price"),
                "is_available": plot.get("is_available", True),
                "is_rented": plot.get("is_rented", False),
                "rent_price": plot.get("rent_price"),
                "business_id": plot.get("business_id"),
                "business_type": business.get("business_type") if business else None,
                "business_icon": bt["icon"] if bt else None,
                "business_level": business.get("level", 1) if business else None
            })
        return {"plots": result, "total": len(result), "limit": limit, "next_cursor": nxt}

    if owner:                                  # a player's own view: always fresh
        return await load()
    key = repr(("plots", limit, cursor, sorted(flt.items(), key=lambda kv: kv[0])))
    return await public_catalog.cached(db, key, load)

@api_router.get("/plots/coords/{x}/{y}")
async def get_plot_by_coords(x: int, y: int):
    """Get plot by coordinates with owner info"""
    plot = (await db.plots.find_one({"x": x, "y": y, "owner": {"$type": "string"}, "archived": {"$ne": True}}, {"_id": 0})
            or await db.plots.find_one({"x": x, "y": y, "archived": {"$ne": True}}, {"_id": 0}))   # owned record first
    
    if not plot:
        price, zone = calculate_plot_price(x, y)
        new_plot = Plot(x=x, y=y, price=price, zone=zone)
        plot_dict = new_plot.model_dump()
        await db.plots.insert_one(plot_dict.copy())
        plot = await db.plots.find_one({"x": x, "y": y}, {"_id": 0})
    
    business = None
    if plot.get("business_id"):
        business = await db.businesses.find_one({"id": plot["business_id"]}, {"_id": 0})
    
    # Get owner info if plot is owned
    owner_info = None
    if plot.get("owner"):
        owner = await db.users.find_one(
            {"$or": [{"wallet_address": plot["owner"]}, {"id": plot.get("owner_id")}]},
            {"_id": 0, "hashed_password": 0, "two_factor_secret": 0, "backup_codes": 0}
        )
        if owner:
            owner_info = {
                "id": owner.get("id"),
                "username": owner.get("username"),
                "display_name": owner.get("display_name") or owner.get("username"),
                "avatar": owner.get("avatar"),
                "level": owner.get("level", 1)
            }
    
    return {
        **plot,
        "business": business,
        "business_info": BUSINESS_TYPES.get(business["business_type"]) if business else None,
        "owner_info": owner_info
    }

@api_router.post("/plots/purchase")
async def purchase_plot(request: PurchasePlotRequest, current_user: User = Depends(get_current_user)):
    return await _purchase_cell(None, request.plot_x, request.plot_y,
                                lambda store: _legacy_cell(store, request, current_user))


async def _legacy_cell(db, request, current_user):
    x, y = request.plot_x, request.plot_y
    lang = current_user.language
    
    # Check player limits
    # Check plot limit - 3 plots max for regular users, unlimited for admins and banks
    is_admin = current_user.is_admin or current_user.role == "ADMIN"
    is_bank = getattr(current_user, 'is_bank', False) or current_user.role == "BANK"
    
    if not is_admin and not is_bank:
        max_plots = 3  # Fixed limit of 3 plots for all regular users
        if len(current_user.plots_owned) >= max_plots:
            raise HTTPException(status_code=400, detail=t("max_plots_reached", lang))
    
    plot = await db.plots.find_one({"x": x, "y": y, "city_id":None, "island_id":None}, {"_id": 0})
    
    if not plot:
        price, zone = calculate_plot_price(x, y)
        new_plot = Plot(x=x, y=y, price=price, zone=zone)
        plot_dict = new_plot.model_dump()
        await db.plots.insert_one(plot_dict.copy())
        plot = await db.plots.find_one({"x": x, "y": y, "city_id":None, "island_id":None}, {"_id": 0})
    
    if plot.get("owner") or not plot.get("is_available", True):
        raise HTTPException(status_code=400, detail=t("plot_not_available", lang))
    
    # Check balance (excluding frozen tender escrow)
    plot_price = plot["price"]
    buyer_doc_for_check = await db.users.find_one({"id": current_user.id}, {"_id": 0}) \
        or await db.users.find_one({"id": current_user.id}, {"_id": 0}) if (current_user.wallet_address or current_user.email) else None
    from core.balance import total_available_ton as _tat
    avail = (await _tat_live(buyer_doc_for_check)) if buyer_doc_for_check else float(current_user.balance_ton or 0)
    if avail + 1e-9 < plot_price:
        raise await _insufficient_funds(buyer_doc_for_check, plot_price)
    
    # Check zone limits
    zone = plot.get("zone", "outskirts")
    zone_limit = ZONES.get(zone, {}).get("plot_limit", 30)
    user_plots_in_zone = await db.plots.count_documents({
        "owner": owner_key(current_user),
        "zone": zone
    })
    if user_plots_in_zone >= zone_limit:
        raise HTTPException(status_code=400, detail=f"Zone limit reached for {zone}")
    
    # Deduct from internal balance.
    # F10 hardening: atomic compare-and-set to prevent double-buy race.
    _upd = await debit_user_split({"id": current_user.id}, plot_price)
    if not _upd.get("ok"):
        raise await _insufficient_funds(buyer_doc_for_check, plot_price)
    
    # Update plot owner
    await db.plots.update_one(
        {"id": plot["id"]},
        {
            "$set": {
                "owner": owner_key(current_user),
                "owner_id": current_user.id,
                "owner_avatar": current_user.avatar,
                "owner_username": current_user.username,
                "is_available": False,
                "purchased_at": datetime.now(timezone.utc).isoformat()
            }
        }
    )
    
    # Update user plots
    await db.users.update_one(
        {"id": current_user.id},
        {"$push": {"plots_owned": plot["id"]}}
    )

    # Record transaction
    tx = Transaction(
        tx_type="purchase_plot",
        from_address=current_user.wallet_address,
        to_address="admin_treasury",
        amount_ton=plot_price,
        plot_id=plot["id"],
        status="completed"
    )
    tx_dict = tx.model_dump()
    tx_dict['created_at'] = tx_dict['created_at'].isoformat()
    await db.transactions.insert_one(tx_dict.copy())
    
    # Record in user transaction history
    import uuid as uuid_module
    history_tx = {
        "id": str(uuid_module.uuid4()),
        "user_id": current_user.id,
        "type": "land_purchase",
        **referral_purchase(_upd, "city"),
        "amount": -plot_price,
        "details": {
            "plot_id": plot["id"],
            "plot_x": x,
            "plot_y": y,
            "zone": zone,
            "price": plot_price
        },
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    import ledger
    await ledger.record(db,"land_sale",plot_price,real_ton=_upd["from_real"],user_id=current_user.id,ref=plot["id"])
    await db.transactions.insert_one(history_tx)
    
    # B2B partner land-sale commission (credit the buyer's partner, if any)
    try:
        from b2b_partners import credit_land_sale
        await credit_land_sale(db, current_user.id, _upd["from_real"], ref=plot["id"])
    except Exception as _e:
        raise

    # Partner task tracking: a land purchase may complete the partner conditions.
    try:
        from routes.partner_programs import check_partner_conditions
        await _notify_after_commit(check_partner_conditions, db, current_user.id)
    except Exception as _e:
        logger.debug(f"check_partner_conditions (plot purchase) failed: {_e}")
    
    # Record admin income
    await db.admin_stats.update_one(
        {"type": "treasury"},
        {
            "$inc": {
                "plot_sales_income": plot_price,
                "total_plot_sales": 1
            }
        },
        upsert=True
    )
    
    logger.info(f"Plot ({x}, {y}) purchased by {current_user.wallet_address} for {plot_price} GRAM")
    
    return {
        "success": True,
        "plot_id": plot["id"],
        "amount_paid": plot_price,
        "new_balance": _upd["balance_ton"],
        "message": f"Plot ({x}, {y}) purchased successfully!"
    }

@api_router.post("/plots/confirm-purchase", include_in_schema=False)
async def confirm_plot_purchase(current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="UNVERIFIED_PLOT_CONFIRMATION_DISABLED")


@api_router.post("/plots/resale", include_in_schema=False)
async def resale_plot(current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="LEGACY_RESALE_DISABLED")


@api_router.post("/plots/buy-resale/{plot_id}", include_in_schema=False)
async def buy_resale_plot(plot_id: str, current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="LEGACY_RESALE_DISABLED")
