"""Selling a business: tax, the referral share, commission."""
import uuid
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from business_config import get_production, BUSINESSES, get_consumption_breakdown, check_resource_requirements
from core.helpers import owner_key
from core import atomic
from api.access import get_current_user
from api.base import _trade_db, db, logger, resolve_business_config
from api.catalog import get_user_identifiers
from api.models import User
from api.referrers import _resolve_user_referrer

api_router = APIRouter(prefix="/api")


# ==================== BUSINESS SALE API ====================

class SellBusinessRequest(BaseModel):
    price: float  # Цена устанавливается продавцом

class CalculateSaleTaxRequest(BaseModel):
    price: float
    business_id: Optional[str] = None

async def get_business_sale_tax_rate(tax_settings: dict, tier: int) -> float:
    """Возвращает ставку налога по тиру бизнеса из настроек админа (core.tax — одно правило для всех каналов)"""
    from core.tax import sale_tax_rate
    return sale_tax_rate(tax_settings, tier)


REFERRAL_RATE = 0.05  # 5% of the trade total is diverted to the seller's referrer


async def _resolve_referral_source_to_bonus(source_business_id):
    """Decide the destination balance for a referral cut based on the level of
    the SELLER's (referral's) source business — the one whose resource was sold.
      • level 0 (staked / not upgraded) OR business missing → BONUS balance
      • level >= 1                                          → REAL balance
    The referrer's own business level is irrelevant. Returns True when the cut
    must go to the referrer's BONUS balance."""
    db = _trade_db()
    src_level = None
    if source_business_id:
        try:
            _biz = await db.businesses.find_one({"id": source_business_id}, {"_id": 0, "level": 1})
            if _biz is not None:
                src_level = int(_biz.get("level", 0) or 0)
        except Exception:
            src_level = 0
    # No business found → bonus (per product rule).
    return (src_level is None) or (src_level <= 0)


async def apply_referral_tax_split(seller_doc, total_cost, seller_tax, source_business_id=None, *, force_bonus=False):
    """If the seller has a referrer, divert 5% of the trade total (capped to the
    collected tax) to the referrer. The DESTINATION depends on the level of the
    seller's (referral's) SOURCE business (see _resolve_referral_source_to_bonus):
      • level 0 / no business → referrer's BONUS balance (bonus_balance)
      • level >= 1            → referrer's REAL balance (balance_ton)
    The same rule applies to B2B partner referrers. `force_bonus` — the sale itself paid the seller in bonus
    (zero_business.seller_paid_in_bonus: no business or a level-0 one): the referrer's cut is bonus too.
    A cut paid on the BONUS balance is a bonus credit, not real taken from the tax: the platform keeps the whole
    real tax (admin_tax = seller_tax) so every real unit the buyer paid stays posted (8.1).
    Returns (admin_tax, referral_amount, referrer_id, to_bonus)."""
    db = _trade_db()
    try:
        referrer_id = (seller_doc or {}).get("referrerId")
        if not referrer_id and seller_doc and seller_doc.get("id") and seller_tax > 0:
            # accounts that recorded the referrer only in ref_by / partner_ref_id (Telegram signups)
            _full = await db.users.find_one({"id": seller_doc["id"]}, {"_id": 0})
            referrer_id = await _resolve_user_referrer(_full or {})
            if referrer_id:
                await db.users.update_one({"id": seller_doc["id"]}, {"$set": {"referrerId": referrer_id}})
        if not referrer_id or seller_tax <= 0:
            return seller_tax, 0.0, None, False

        to_bonus = force_bonus or await _resolve_referral_source_to_bonus(source_business_id)
        balance_field = "bonus_balance" if to_bonus else "balance_ton"
        # Real earnings keep feeding the historical counter; bonus earnings are
        # tracked separately so the two never get mixed up in stats/UI.
        earned_counter = "totalReferralBonusEarned" if to_bonus else "totalEarnedFromReferrals"

        # Point 5: if the referrer is a B2B partner, credit the admin-configured
        # income_percent of the trade to the partner (capped to the collected
        # tax). Same bonus/real destination rule applies.
        try:
            from routes.partner_programs import is_partner_referrer
            program = await is_partner_referrer(db, referrer_id)
        except Exception:
            if atomic.active():
                raise
            program = None
        if program:
            pct = float(program.get("income_percent") or 0) / 100.0
            if pct <= 0:
                return seller_tax, 0.0, None, False
            partner_amount = round(min(total_cost * pct, seller_tax), 6)
            if partner_amount <= 0:
                return seller_tax, 0.0, None, False
            upd = await db.users.update_one(
                {"id": referrer_id},
                {"$inc": {balance_field: partner_amount,
                          earned_counter: partner_amount,
                          "b2b_earned_city": partner_amount * 1000.0}},
            )
            if upd.matched_count == 0:
                return seller_tax, 0.0, None, False
            return (seller_tax if to_bonus else round(seller_tax - partner_amount, 6)), partner_amount, referrer_id, to_bonus
        referral_amount = round(min(total_cost * REFERRAL_RATE, seller_tax), 6)
        if referral_amount <= 0:
            return seller_tax, 0.0, None, False
        upd = await db.users.update_one(
            {"id": referrer_id},
            {"$inc": {balance_field: referral_amount, earned_counter: referral_amount}},
        )
        if upd.matched_count == 0:
            # Referrer no longer exists → the whole tax goes to the admin treasury.
            return seller_tax, 0.0, None, False
        admin_tax = seller_tax if to_bonus else round(seller_tax - referral_amount, 6)
        return admin_tax, referral_amount, referrer_id, to_bonus
    except Exception as e:
        if atomic.active():
            raise
        logger.error(f"referral tax split error: {e}")
        return seller_tax, 0.0, None, False


@api_router.post("/business/calculate-sale-tax")
async def calculate_sale_tax(data: CalculateSaleTaxRequest):
    """Рассчитать налог с продажи (показать пользователю перед продажей)"""
    tax_settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    
    # Определяем тир бизнеса для корректного налога
    tier = 1
    if data.business_id:
        biz = await db.businesses.find_one({"id": data.business_id}, {"_id": 0, "business_type": 1})
        if biz:
            biz_cfg = resolve_business_config(biz.get("business_type", ""))
            tier = biz_cfg.get("tier", 1)
    
    tax_rate = await get_business_sale_tax_rate(tax_settings, tier)
    
    tax_amount = data.price * tax_rate
    seller_receives = data.price - tax_amount

    # P1.7: compute the minimum allowed price so the UI can show it in both
    # TON and $CITY (1 TON = 1000 $CITY). Mirrors the rule enforced in
    # /business/{id}/sell: min = base_value*0.5 + plot_price*0.5.
    min_price = None
    if data.business_id:
        biz_full = await db.businesses.find_one({"id": data.business_id}, {"_id": 0})
        if biz_full:
            biz_cfg2 = resolve_business_config(biz_full.get("business_type", ""))
            base_value = biz_cfg2.get("base_cost_ton", 5) * biz_full.get("level", 1)
            plot_price = 0.0
            plot_doc = await db.plots.find_one({"id": biz_full.get("plot_id")}, {"_id": 0, "price": 1})
            if plot_doc:
                plot_price = float(plot_doc.get("price", 0) or 0)
            else:
                biz_x = biz_full.get("x") if biz_full.get("x") is not None else biz_full.get("plot_x")
                biz_y = biz_full.get("y") if biz_full.get("y") is not None else biz_full.get("plot_y")
                biz_island = biz_full.get("island_id") or biz_full.get("city_id") or "ton_island"
                if biz_x is not None and biz_y is not None:
                    island_doc = await db.islands.find_one({"id": biz_island}, {"_id": 0, "cells": 1})
                    if island_doc:
                        for c in island_doc.get("cells", []) or []:
                            if c.get("x") == biz_x and c.get("y") == biz_y:
                                plot_price = float(c.get("price_ton") or c.get("price") or 0)
                                break
            min_price = round(base_value * 0.5 + plot_price * 0.5, 4)

    return {
        "price": data.price,
        "tax_rate": tax_rate,
        "tax_rate_percent": f"{tax_rate * 100:.0f}%",
        "tax_amount": round(tax_amount, 4),
        "seller_receives": round(seller_receives, 4),
        "tier": tier,
        "min_price": min_price,
        "min_price_city": round(min_price * 1000, 0) if min_price is not None else None,
    }

@api_router.post("/business/{business_id}/sell")
async def sell_business(business_id: str, data: SellBusinessRequest, current_user: User = Depends(get_current_user)):
    return await atomic.run(db, lambda store: _sell_business(store, business_id, data, current_user))


async def _sell_business(db, business_id, data, current_user):
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    from rental import assert_not_rented as _anr
    _anr(business)                         # a rented business can't be sold
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    if int(business.get("level", 1) or 0) == 0:
        raise HTTPException(status_code=403, detail="Бизнес нулевого уровня нельзя продать. Прокачайте его до 1 уровня.")
    
    # Получаем пользователя и все его идентификаторы
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="User not found")
    
    user = ui["user"]
    user_ids = ui["ids"]
    
    # Проверяем владельца - по всем возможным идентификаторам
    biz_owner = business.get("owner")
    biz_owner_wallet = business.get("owner_wallet")
    
    is_owner = (
        biz_owner in user_ids or
        biz_owner_wallet in user_ids or
        (biz_owner_wallet and biz_owner_wallet == current_user.wallet_address)
    )
    
    if not is_owner:
        raise HTTPException(status_code=403, detail="Это не ваш бизнес")
    
    # Получаем участок: ищем сначала в db.plots, затем в db.islands.cells (GRAM Island)
    plot = await db.plots.find_one({"id": business.get("plot_id")}, {"_id": 0})
    if not plot:
        biz_x = business.get("x") if business.get("x") is not None else business.get("plot_x")
        biz_y = business.get("y") if business.get("y") is not None else business.get("plot_y")
        biz_island = business.get("island_id") or business.get("city_id") or "ton_island"
        if biz_x is not None and biz_y is not None:
            island_doc = await db.islands.find_one({"id": biz_island}, {"_id": 0})
            if island_doc:
                for c in island_doc.get("cells", []) or []:
                    if c.get("x") == biz_x and c.get("y") == biz_y:
                        plot = {
                            "id": business.get("plot_id") or f"island:{biz_island}:{biz_x}:{biz_y}",
                            "x": biz_x,
                            "y": biz_y,
                            "city_id": biz_island,
                            "island_id": biz_island,
                            "owner": c.get("owner"),
                            "price": c.get("price_ton") or c.get("price") or 0,
                            "_island_cell": True,
                        }
                        break
    if not plot:
        raise HTTPException(status_code=404, detail="Участок не найден")
    
    user_id = user.get("id")
    
    # Проверяем что нет активного кредита под залог этого бизнеса
    active_credit = await db.credits.find_one({
        "collateral_business_id": business_id,
        "status": {"$in": ["active", "overdue"]}
    })
    if active_credit:
        raise HTTPException(status_code=400, detail="Нельзя выставить на продажу — сначала погасите кредит по этому бизнесу")
    
    # Проверяем что не на продаже
    existing = await db.land_listings.find_one({
        "plot_id": plot["id"],
        "status": "active"
    })
    if existing:
        raise HTTPException(status_code=400, detail="This property is already listed for sale")
    
    # Минимальная цена
    biz_config = resolve_business_config(business.get("business_type"))
    base_value = biz_config.get("base_cost_ton", 5) * business.get("level", 1)
    min_price = base_value * 0.5 + (plot.get("price", 0) * 0.5)
    
    if data.price < min_price:
        # P1.7: show the minimum in BOTH currencies (1 TON = 1000 $CITY)
        raise HTTPException(
            status_code=400,
            detail=f"Минимальная цена: {min_price:.2f} GRAM ({min_price * 1000:,.0f} $CITY)".replace(",", " "),
        )
    
    # Рассчитываем налог из админ настроек по тиру бизнеса
    tax_settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    biz_tier = biz_config.get("tier", 1)
    tax_rate = await get_business_sale_tax_rate(tax_settings, biz_tier)
    
    tax = data.price * tax_rate
    seller_receives = data.price - tax
    
    # Получаем город
    city = await db.cities.find_one({"id": plot.get("city_id")}, {"_id": 0, "name": 1})
    
    # Handle city name - default to GRAM Island for island plots
    city_name = "GRAM Island"
    if city:
        name = city.get("name")
        if isinstance(name, dict):
            city_name = name.get("ru") or name.get("en") or "GRAM Island"
        elif isinstance(name, str):
            city_name = name
    elif plot.get("city_id") == "ton_island" or plot.get("island_id") == "ton_island":
        city_name = "GRAM Island"
    
    # Создаём листинг
    listing = {
        "id": str(uuid.uuid4()),
        "plot_id": plot["id"],
        "business_id": business_id,
        "city_id": plot.get("city_id") or plot.get("island_id") or "ton_island",
        "city_name": city_name,
        "x": plot.get("x"),
        "y": plot.get("y"),
        "seller_id": owner_key(current_user),
        "seller_user_id": user_id,
        "seller_username": user.get("username", "Anonymous"),
        "price": data.price,
        "tax_amount": round(tax, 4),
        "seller_receives": round(seller_receives, 4),
        "business": {
            "type": business.get("business_type"),
            "level": business.get("level", 1),
            "durability": business.get("durability", 100),
            "xp": business.get("xp", 0),
            "icon": biz_config.get("icon", ""),
            "name": biz_config.get("name", {}),
            "tier": biz_config.get("tier", 1),
            "produces": biz_config.get("produces", ""),
            "production_per_day": get_production(business.get("business_type", ""), business.get("level", 1)),
            "consumes": get_consumption_breakdown(business.get("business_type", ""), business.get("level", 1))
        },
        "original_plot_price": plot.get("price", 0),
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.land_listings.insert_one(listing.copy())
    
    # Mark business as on_sale
    await db.businesses.update_one(
        {"id": business_id},
        {"$set": {"on_sale": True, "listing_id": listing["id"], "status": "on_sale"}}
    )
    
    # Mark plot as on_sale (in db.plots if exists, else in island cell)
    if not plot.get("_island_cell"):
        await db.plots.update_one(
            {"id": plot["id"]},
            {"$set": {"on_sale": True, "listing_id": listing["id"]}}
        )
    else:
        await db.islands.update_one(
            {"id": plot.get("island_id") or "ton_island", "cells.x": plot["x"], "cells.y": plot["y"]},
            {"$set": {"cells.$.on_sale": True, "cells.$.listing_id": listing["id"]}}
        )
    
    logger.info(f"Business sale listing created: {business_id} @ {data.price} GRAM")
    
    return {
        "status": "listed",
        "listing": listing,
        "message": f"После продажи вы получите {seller_receives:.4f} GRAM (налог {tax:.4f} GRAM)"
    }


@api_router.get("/business/{business_id}/resource-status")
async def _owner_stock(business: dict) -> dict:
    """The REAL stock of a business owner (user.resources) — the per-business
    storage.items counter is a legacy tally that only grew."""
    owner = business.get("owner")
    if not owner:
        return {}
    u = await db.users.find_one({"$or": [{"id": owner}, {"wallet_address": owner}, {"email": owner}]}, {"_id": 0, "resources": 1})
    return {k: float(v or 0) for k, v in ((u or {}).get("resources") or {}).items()}


async def check_business_resources(business_id: str, current_user: User = Depends(get_current_user)):
    """Проверить статус ресурсов бизнеса"""
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    
    biz_type = business.get("business_type")
    level = business.get("level", 1)
    
    # Доступные ресурсы — настоящий склад владельца (user.resources)
    available_resources = await _owner_stock(business)
    
    # Проверяем требования
    status = check_resource_requirements(biz_type, level, available_resources)
    
    config = BUSINESSES.get(biz_type, {})
    
    return {
        "business_id": business_id,
        "business_type": biz_type,
        "level": level,
        "consumes": get_consumption_breakdown(biz_type, level),
        "can_operate": status["can_operate"],
        "missing_resources": status["missing"],
        "reason": status["reason"],
        "storage": available_resources
    }
