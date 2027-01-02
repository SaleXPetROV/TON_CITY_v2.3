"""Selling land and businesses between players."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from core.referral_qualification import purchase as referral_purchase
from core.settlement import settle, credit_proceeds
from core.money import number
from business_config import BUSINESSES
from core.helpers import owner_key
from core.credit_repayment import apply_credit_deduction, estimate_credit_deduction
from core import loan_funding, atomic, treasury
from api.access import get_current_user
from api.base import db, logger, manager, resolve_business_config
from api.business_sales import get_business_sale_tax_rate
from api.catalog import _insufficient_funds, _tat_live, debit_user_split
from api.marketplace import _enrich_seller_usernames, _notify_after_commit
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== LAND MARKETPLACE ====================

class LandListingRequest(BaseModel):
    plot_id: str
    price: float  # Цена устанавливается продавцом

class BuyLandRequest(BaseModel):
    listing_id: str

@api_router.post("/market/land/list")
async def create_land_listing(data: LandListingRequest, current_user: User = Depends(get_current_user)):
    return await atomic.run(db, lambda store: _list_land(store, data, current_user))


async def _list_land(db, data, current_user):
    import math
    if not math.isfinite(data.price) or data.price <= 0 or round(data.price, 6) != data.price:
        raise HTTPException(422, "invalid_listing_price")
    # Получаем участок
    plot = await db.plots.find_one({"id": data.plot_id}, {"_id": 0})
    
    if not plot:
        raise HTTPException(status_code=404, detail="Участок не найден")
    
    # Проверяем владельца (по user.id)
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    user_id = user.get("id", str(user.get("_id")))
    
    if not plot.get("owner") or plot["owner"] not in (user_id, current_user.wallet_address):
        raise HTTPException(status_code=403, detail="You don't own this plot")
    
    # Проверяем что участок не уже на продаже
    # a business that is rented out can't be listed (the plot stays the owner's during the rental)
    _biz_on_plot = await db.businesses.find_one({"$or": [{"plot_id": data.plot_id}, {"id": plot.get("business_id")}]},
                                                {"_id": 0, "rental_id": 1}) if plot else None
    from rental import assert_not_rented as _anr
    _anr(_biz_on_plot)
    existing = await db.land_listings.find_one({"plot_id": data.plot_id, "status": "active"})
    if existing:
        raise HTTPException(status_code=400, detail="Этот участок уже выставлен на продажу. Сначала отмените текущий листинг.")
    
    # Минимальная цена - 50% от изначальной
    min_price = plot.get("price", 0.1) * 0.5
    if data.price < min_price:
        raise HTTPException(status_code=400, detail=f"Price too low. Minimum: {min_price:.4f} GRAM")
    
    # Получаем информацию о городе/острова
    city_id = plot.get("city_id") or plot.get("island_id") or "ton_island"
    city = await db.cities.find_one({"id": city_id}, {"_id": 0, "name": 1})
    
    # Handle localized name - default to GRAM Island for island plots
    city_name = "GRAM Island"
    if city:
        name = city.get("name")
        if isinstance(name, dict):
            city_name = name.get("ru") or name.get("en") or "GRAM Island"
        elif isinstance(name, str):
            city_name = name
    elif city_id == "ton_island":
        city_name = "GRAM Island"
    
    # Получаем бизнес на участке (если есть). Учитываем разные схемы хранения координат:
    #   • Плоты-острова (GRAM Island) хранят бизнес с полями `x`/`y` и `island_id`.
    #   • Плоты-города хранят бизнес с полями `plot_x`/`plot_y` и `city_id`.
    #   • Также поддерживаем прямую ссылку через plot.business_id.
    plot_city_id = plot.get("city_id") or plot.get("island_id") or "ton_island"
    business_search_or = [
        {"city_id": plot_city_id, "plot_x": plot.get("x"), "plot_y": plot.get("y")},
        {"island_id": plot_city_id, "plot_x": plot.get("x"), "plot_y": plot.get("y")},
        {"city_id": plot_city_id, "x": plot.get("x"), "y": plot.get("y")},
        {"island_id": plot_city_id, "x": plot.get("x"), "y": plot.get("y")},
        {"plot_id": plot.get("id")},
    ]
    if plot.get("business_id"):
        business_search_or.append({"id": plot.get("business_id")})
    business = await db.businesses.find_one({"$or": business_search_or}, {"_id": 0})
    
    business_info = None
    if business:
        if await db.credits.find_one({"collateral_business_id":business.get("id"),"status":{"$in":loan_funding.OPEN}}):
            raise HTTPException(409, "collateral_pledged")
        # Считаем связи
        connections_count = len(business.get("connected_businesses", []))
        business_info = {
            "type": business.get("business_type"),
            "level": business.get("level", 1),
            "connections": connections_count,
            "xp": business.get("xp", 0)
        }
    
    listing = {
        "id": str(uuid.uuid4()),
        "plot_id": data.plot_id,
        "city_id": plot.get("city_id") or plot.get("island_id") or "ton_island",
        "city_name": city_name,
        "x": plot.get("x"),
        "y": plot.get("y"),
        "seller_id": user.get("id") or current_user.id,
        "seller_wallet": current_user.wallet_address,
        "seller_username": user.get("username") or user.get("display_name", "Anonymous"),
        "original_price": plot.get("price", 0),
        "price": data.price,
        "business_id": (business or {}).get("id"),
        "business": business_info,
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.land_listings.insert_one(listing.copy())
    
    # Mark plot as on_sale
    await db.plots.update_one(
        {"id": data.plot_id},
        {"$set": {"on_sale": True, "listing_id": listing["id"]}}
    )
    
    # If there's a business, mark it as on_sale too
    if business:
        await db.businesses.update_one(
            {"id": business.get("id")},
            {"$set": {"on_sale": True, "listing_id": listing["id"], "status": "on_sale"}}
        )
        # V6: T3 on sale → pause its open alliance offers (vassals lose the buff via on_sale check)
        biz_cfg_for_pause = BUSINESSES.get(business.get("business_type", ""), {})
        if biz_cfg_for_pause.get("tier", 1) == 3:
            await db.alliance_offers.update_many(
                {"patron_business_id": business.get("id"), "status": "open"},
                {"$set": {
                    "status": "paused",
                    "paused_reason": "patron_on_sale",
                    "paused_at": datetime.now(timezone.utc).isoformat(),
                }}
            )
    
    logger.info(f"Land listing created: plot {data.plot_id} @ {data.price} GRAM by {current_user.username}")

    # Estimate credit deduction for this prospective sale (post-tax estimate)
    credit_estimate = await estimate_credit_deduction(
        db,
        user.get("id"),
        data.price,
        seller_wallet=current_user.wallet_address,
    )

    return {"status": "listed", "listing": listing, "credit_estimate": credit_estimate}

@api_router.get("/market/land/listings")
async def get_land_listings(city_id: str = None, sort_by: str = "price", has_business: bool = None):
    """Получить все активные предложения земли"""
    query = {"status": "active"}
    
    if city_id:
        query["city_id"] = city_id
    
    if has_business is not None:
        if has_business:
            query["business"] = {"$ne": None}
        else:
            query["business"] = None
    
    sort_field = "price" if sort_by == "price" else "created_at"
    sort_order = 1 if sort_by == "price" else -1
    
    listings = await db.land_listings.find(query, {"_id": 0}).sort(sort_field, sort_order).to_list(100)
    await _enrich_seller_usernames(listings)
    
    return {"listings": listings, "total": len(listings)}

@api_router.post("/market/land/buy")
async def buy_land_from_market(data: BuyLandRequest, current_user: User = Depends(get_current_user)):
    return await atomic.once(db, "land_sale", current_user.id, data.listing_id, {"listing": data.listing_id},
                             lambda store, op: _buy_land(store, data, current_user))


async def _buy_land(db, data, current_user):
    """Купить участок земли с маркетплейса"""
    listing = await db.land_listings.find_one({"id": data.listing_id, "status": "active"}, {"_id": 0})
    
    if not listing:
        # ТЗ H4: лот существует, но уже продан/в обработке у другого покупателя —
        # это конфликт гонки (409), а не «не найдено». Несуществующий лот — 404.
        if await db.land_listings.find_one({"id": data.listing_id}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="LISTING_SOLD")
        raise HTTPException(status_code=404, detail="Listing not found or no longer active")
    
    # Check if buyer is trying to buy their own listing (compare by user ID)
    buyer = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    
    if not buyer:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    buyer_id = buyer.get("id") or current_user.id
    
    # Check both seller_id and seller_user_id (for backward compatibility)
    seller_id = listing.get("seller_id") or listing.get("seller_user_id")
    if seller_id == buyer_id or (current_user.wallet_address and seller_id == current_user.wallet_address):
        raise HTTPException(status_code=400, detail="Нельзя купить свой собственный листинг")

    # ── Level-0 (застолблённый) business lot ──────────────────────────────
    # Buyer pays real TON → ADMIN, receives a normal level-1 business (empty
    # storage). Old owner loses it (can claim again) and gets a localized notice.
    if listing.get("is_zero_business"):
        import zero_business as _zb
        _buyer_ids = {buyer.get("id"), buyer.get("wallet_address"), buyer.get("email")}
        if await _zb.has_zero_business(db, _buyer_ids):
            raise HTTPException(status_code=423, detail="Пока у вас есть бизнес 0 уровня, покупки недоступны. Прокачайте его до 1 уровня.")
        price = float(listing.get("price", 0) or 0)
        # ── Race-safe: claim the listing atomically (active→processing) so two
        # buyers can't both take the same Level-0 lot. ──
        _claim = await db.land_listings.find_one_and_update(
            {"id": data.listing_id, "status": "active"},
            {"$set": {"status": "processing"}},
        )
        if not _claim:
            raise HTTPException(status_code=409, detail="LISTING_SOLD")
        _upd_b = await debit_user_split({"id": buyer_id}, price, use_bonus=False)
        if not _upd_b["ok"]:
            await db.land_listings.update_one({"id": data.listing_id}, {"$set": {"status": "active"}})
            raise HTTPException(status_code=400, detail="Недостаточно средств")
        biz_id = listing.get("business_id")
        # Atomically take the business ONLY while it is still Level-0. If the
        # staker upgraded it 0→1 at the same moment, this returns None → the
        # staker wins, the buyer is refunded and told the lot is already sold.
        biz = await db.businesses.find_one_and_update(
            {"id": biz_id, "level": 0},
            {"$set": {"owner": buyer_id, "owner_wallet": current_user.wallet_address,
                      "owner_username": buyer.get("username"), "level": 1, "on_sale": False},
             "$unset": {"is_zero_business": "", "zero_map_price": "", "zero_listing_id": "", "listing_id": "", "lease_ton_bonus": "", "zero_trial": "", "lease_bonus_earned": ""}},
        )
        if not biz:
            await db.users.update_one({"id": buyer_id}, {"$inc": {"balance_ton": price}})
            await db.land_listings.update_one({"id": data.listing_id}, {"$set": {"status": "active"}})
            raise HTTPException(status_code=409, detail="LISTING_SOLD")
        old_owner_id = biz.get("owner")
        old_owner = await db.users.find_one(
            {"$or": [{"id": old_owner_id}, {"wallet_address": old_owner_id}]}, {"_id": 0}
        )
        # Reclaim the tier-3 lease welcome bonus from the former owner — the lease
        # ended (bought by another player) without them buying it out to level 1.
        try:
            # owner's rule: the free business leaves together with the bonus earned on it
            import zero_lease as _zl
            await _zl.lease_lost(db, biz, old_owner_id, old_owner)
        except Exception:
            if atomic.active():
                raise
            logger.exception("zero lot sale: lease bonus clawback failed for %s", biz_id)
        from business_config import get_storage_capacity as _gsc
        await db.businesses.update_one(
            {"id": biz_id},
            {"$set": {"owner": buyer_id, "owner_wallet": current_user.wallet_address,
                      "owner_username": buyer.get("username"), "level": 1,
                      "storage.items": {}, "storage.capacity": _gsc(biz.get("business_type"), 1), "on_sale": False},
             "$unset": {"is_zero_business": "", "zero_map_price": "", "zero_listing_id": "", "listing_id": "", "lease_ton_bonus": "", "zero_trial": ""}}
        )
        await db.plots.update_one(
            {"id": listing.get("plot_id")},
            {"$set": {"owner": buyer_id, "owner_username": buyer.get("username"),
                      "business.level": 1, "business.owner": buyer_id},
             "$unset": {"on_sale": "", "listing_id": "", "business.is_zero_business": "", "business.zero_listing_id": ""}}
        )
        if old_owner_id:
            await db.users.update_one(
                {"$or": [{"id": old_owner_id}, {"wallet_address": old_owner_id}]},
                {"$pull": {"plots_owned": listing.get("plot_id"), "businesses_owned": biz_id}},
            )
        await db.users.update_one(
            {"id": buyer_id},
            {"$addToSet": {"plots_owned": listing.get("plot_id"), "businesses_owned": biz_id},
             "$set": {"is_active_investor": True}},
        )
        await treasury.add(db, {"zero_business_income": price})
        try:
            import ledger as _ledger
            await _ledger.record(db, "zero_business", price, user_id=buyer_id, ref=biz_id, note="Выкуп бизнеса уровня 0")
        except Exception:
            if atomic.active():
                raise
            pass
        await db.land_listings.update_one(
            {"id": data.listing_id},
            {"$set": {"status": "sold", "buyer_id": buyer_id, "sold_at": datetime.now(timezone.utc).isoformat()}},
        )
        await db.transactions.insert_one({
            "id": str(uuid.uuid4()), "user_id": buyer_id, "business_id": biz_id,
            "type": "business_purchase", "amount_ton": price, "amount": -price,
            "listing_id": data.listing_id, **referral_purchase(_upd_b, "buyout"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        await _notify_after_commit(_zb.notify_zero_bought, db, old_owner, uuid, datetime, timezone, manager)
        return {"status": "purchased", "plot_id": listing.get("plot_id"),
                "total_paid": price, "level": 1, "is_zero_business": True,
                "new_balance": _upd_b.get("balance_ton", 0)}
    
    # Проверяем баланс покупателя (исключая заморозку по контрактам)
    from core.balance import total_available_ton as _tat
    if (await _tat_live(buyer)) + 1e-9 < listing["price"]:
        raise await _insufficient_funds(buyer, listing["price"])
    
    # Проверяем лимит участков (максимум 3)
    buyer_ids = [buyer_id]
    if current_user.wallet_address:
        buyer_ids.append(current_user.wallet_address)
    
    # Determine privileges: only admins bypass limits
    is_admin = bool(buyer.get("is_admin", False)) or buyer.get("role") == "ADMIN"
    
    # Count owned plots
    owned_plots_count = await db.plots.count_documents({
        "$or": [{"owner": uid} for uid in buyer_ids],
        "on_sale": {"$ne": True}
    })
    
    # Also count from island cells
    island = await db.islands.find_one({"id": "ton_island"})
    if island and 'cells' in island:
        for cell in island['cells']:
            if cell.get('owner') in buyer_ids and not cell.get('on_sale'):
                owned_plots_count += 1
    
    MAX_PLOTS_PER_USER = 3
    if not is_admin and owned_plots_count >= MAX_PLOTS_PER_USER:
        raise HTTPException(status_code=400, detail=f"У вас уже лимит участков ({MAX_PLOTS_PER_USER}). Продайте один из участков чтобы купить новый.")
    
    # Business-specific limits: max 3 total, max 1 Tier-3 (admins bypass)
    listing_business = listing.get("business") or {}
    listing_business_type = listing_business.get("type") if isinstance(listing_business, dict) else None
    if listing_business_type:
        from core.helpers import check_business_purchase_limits as _cbpl
        ok, err = await _cbpl(db, buyer, set(buyer_ids), listing_business_type)
        if not ok:
            raise HTTPException(status_code=400, detail=err)
    
    # Налог с продавца - используем сохранённую сумму из листинга (рассчитана по тиру при листинге)
    # Fallback: если listing.tax_amount не задан, считаем по тиру из текущих настроек
    if listing.get("tax_amount") is not None and listing.get("seller_receives") is not None:
        seller_tax = listing["tax_amount"]
        seller_receives = listing["seller_receives"]
    else:
        tax_settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
        biz_info = listing.get("business", {})
        biz_type = biz_info.get("type") if biz_info else None
        biz_tier = 1
        if biz_type:
            cfg = resolve_business_config(biz_type)
            biz_tier = cfg.get("tier", 1)
        tax_rate = await get_business_sale_tax_rate(tax_settings, biz_tier)
        seller_tax = listing["price"] * tax_rate
        seller_receives = listing["price"] - seller_tax
    
    # ── Правило бонусных средств для покупки БИЗНЕСА ─────────────────────────
    # Бонусным балансом (bonus_balance) можно оплачивать покупку бизнеса на
    # маркетплейсе ТОЛЬКО если у покупателя есть хотя бы 1 бизнес 1-го уровня.
    # Иначе бонус для этой покупки не используется — нужен реальный TON.
    is_business_listing = listing.get("business") is not None
    allow_bonus = True
    if is_business_listing:
        has_level1_business = await db.businesses.count_documents({
            "$or": [{"owner": uid} for uid in buyer_ids],
            "level": {"$gte": 1},
            "is_zero_business": {"$ne": True},
        }) > 0
        if not has_level1_business:
            allow_bonus = False
            from core.balance import total_available_ton as _tat_real
            real_available = _tat_real({**buyer, "bonus_balance": 0.0})
            if real_available + 1e-9 < listing["price"]:
                raise HTTPException(
                    status_code=403,
                    detail="Покупка бизнеса за бонусные средства доступна только игрокам, у которых есть хотя бы один бизнес 1 уровня. Пополните реальный баланс или прокачайте бизнес до 1 уровня.",
                )

    # A defaulted loan must not be extinguished using promotional funds.
    if listing.get("is_seized") and listing.get("seizure_reason") == "credit_default":
        allow_bonus = False
    # ── Race-safe: claim the listing atomically (active→processing) FIRST so two
    # buyers can't both purchase the same plot/business. Loser gets LISTING_SOLD. ──
    _land_claim = await db.land_listings.find_one_and_update(
        {"id": data.listing_id, "status": "active"},
        {"$set": {"status": "processing"}},
    )
    if not _land_claim:
        raise HTTPException(status_code=409, detail="LISTING_SOLD")
    # Обновляем баланс покупателя (по id). Atomic compare-and-set.
    # use_bonus зависит от правила выше: без бизнеса 1 ур. бонус не тратится.
    financed = None
    held = 0
    if listing.get("seizure_reason") == "credit_default" and listing.get("credit_id"):
        financed = await db.credits.find_one({"id":listing["credit_id"], "contract_version":2})
        if financed:
            if financed["status"] != "defaulted" or financed.get("seized_listing_id") != data.listing_id:
                raise HTTPException(409,"seized_loan_changed")
            held = min(financed["remaining"], settle({"from_real":listing["price"],"from_bonus":0}, seller_receives).real)
            if held:
                await loan_funding.collect(db, financed, held, datetime.now(timezone.utc).isoformat(), "collateral", payer=buyer_id)
    to_charge = float(number(listing["price"]) - number(held))
    if to_charge:
        _upd_buyer = await debit_user_split({"id": buyer_id}, to_charge, use_bonus=allow_bonus)
    else:
        _upd_buyer = {"ok":True,"from_real":0,"from_bonus":0,"balance_ton":(await db.users.find_one({"id":buyer_id}))["balance_ton"]}
    if held and _upd_buyer.get("ok"):
        _upd_buyer["from_real"] = listing["price"]
    if not _upd_buyer.get("ok"):
        await db.land_listings.update_one({"id": data.listing_id}, {"$set": {"status": "active"}})
        raise await _insufficient_funds(buyer, listing["price"])
    new_buyer_balance = _upd_buyer.get("balance_ton", 0)
    # Owner's rule, as for resources: the seller gets what the buyer paid with — real → real, bonus → bonus,
    # a mixed payment in the same proportion after tax (a level-0 business is never sold by its owner: its forced
    # lot pays the City, see above).
    # Bare land (no business on it): the general rule 1 — a seller with no business or a level-0 one is paid on the
    # bonus balance, the buyer's real goes to the City treasury (bonus_settlement_real), as for resources.
    land_bonus_only = False
    if not listing.get("business") and not listing.get("is_seized"):
        import zero_business as _zb
        land_bonus_only = await _zb.seller_paid_in_bonus(db, {x for x in (
            listing.get("seller_id"), listing.get("seller_user_id"), listing.get("seller_wallet")) if x})
    split = settle(_upd_buyer, seller_receives, bonus_only=land_bonus_only)
    seller_receives, seller_tax = split.proceeds, split.fee
    if split.converted_real:
        from core.settlement import book_converted_real
        await book_converted_real(db, f"land:{data.listing_id}", buyer_id, split, reference=data.listing_id,
                                  note=f"land {listing.get('plot_id') or ''}")

    # Обновляем баланс продавца (по seller_id или seller_user_id).
    # For a SEIZED business the marketplace seller is "GRAM CITY"; the sale
    # proceeds actually belong to the FORMER owner. For a credit-default seizure
    # the outstanding debt is repaid first and only the remainder reaches them.
    is_seized_listing = bool(listing.get("is_seized"))
    seizure_reason = listing.get("seizure_reason")
    former_owner_id = listing.get("former_owner_id")
    seller_id = listing.get("seller_id") or listing.get("seller_user_id")
    seizure_debt_repaid = 0.0
    if is_seized_listing:
        proceeds = seller_receives
        if seizure_reason == "inactivity":
            # Изъятие за неактивность: нулевой бизнес → 100% государству,
            # бизнес 1+ уровня → 30% бывшему владельцу, остальное государству.
            former_level = int(listing.get("former_level", 1) or 0)
            owner_share = 0.0 if former_level <= 0 else round(seller_receives * 0.30, 6)
            state_share = round(max(0.0, seller_receives - owner_share), 6)
            if state_share > 0:
                await treasury.add(db, {"seized_inactivity_income": state_share, "total_tax": state_share})
                try:
                    import ledger as _ledger
                    await _ledger.record(db, "seized_business", state_share, real_ton=_ledger.real_part(listing["price"], _upd_buyer.get("from_real"), state_share), user_id=buyer_id, ref=data.listing_id)
                except Exception:
                    if atomic.active():
                        raise
                    pass
            if former_owner_id and owner_share > 0:
                await db.users.update_one(
                    {"$or": [{"id": former_owner_id}, {"wallet_address": former_owner_id}]},
                    {"$inc": settle(_upd_buyer, owner_share).increments()},
                )
        else:
            if financed:
                seizure_debt_repaid = held
                proceeds = round(proceeds - held, 6)
            elif seizure_reason == "credit_default" and listing.get("credit_id"):
                _cr = await db.credits.find_one({"id": listing["credit_id"]}, {"_id": 0})
                if _cr:
                    remaining = float(_cr.get("remaining", 0) or 0)
                    repay = min(remaining, proceeds)
                    if repay > 0:
                        await db.credits.update_one({"id": listing["credit_id"]}, {"$set": {
                            "remaining": round(remaining - repay, 6),
                            "paid": round(float(_cr.get("paid", 0) or 0) + repay, 6),
                            "status": "paid" if (remaining - repay) <= 1e-9 else "defaulted",
                        }})
                        seizure_debt_repaid = round(repay, 6)
                        proceeds = round(proceeds - repay, 6)
            if former_owner_id and proceeds > 0:
                await db.users.update_one(
                    {"$or": [{"id": former_owner_id}, {"wallet_address": former_owner_id}]},
                    {"$inc": settle(_upd_buyer, proceeds).increments()},
                )
    else:
        # the price of the player's own land / business is not earned with a free lease: never taken back with it
        if not seller_id or not await credit_proceeds(db, {"$or": [{"id": seller_id}, {"wallet_address": seller_id}]},
                                                      split, lease_bonus=False):
            raise HTTPException(409, "seller_missing")

    if not is_seized_listing and split.real_fee:
        from b2b_partners import credit_yield
        await credit_yield(db, seller_id, split.real, split.real_fee, buyer_id)

    # === CREDIT REPAYMENT: withhold seller's configured % from this sale ===
    # Skipped for seized listings — their proceeds/debt were handled above.
    has_business = listing.get("business") is not None
    credit_total_deducted, credit_details = (0.0, [])
    if not is_seized_listing:
        credit_total_deducted, credit_details = await apply_credit_deduction(
        db,
        seller_id,
        split.real,
        seller_wallet=listing.get("seller_wallet"),
        source="business_sale" if has_business else "land_sale",
        context={
            "listing_id": data.listing_id,
            "plot_id": listing.get("plot_id"),
            "x": listing.get("x"),
            "y": listing.get("y"),
            "sale_amount_ton": seller_receives,
        },
    )
    
    # Передаём владение участком
    if not listing.get("plot_id"):
        raise HTTPException(409, "plot_missing")
    plot_filter = {"id": listing["plot_id"]}
    if not is_seized_listing:
        owners = [x for x in (seller_id, listing.get("seller_wallet"), listing.get("seller_user_id")) if x]
        plot_filter.update(owner={"$in": owners}, listing_id=data.listing_id, on_sale=True)
    transferred = await db.plots.update_one(
        plot_filter,
        {"$set": {
            "owner": buyer_id,
            "owner_username": buyer.get("username"),
            "owner_avatar": buyer.get("avatar"),
            "purchased_at": datetime.now(timezone.utc).isoformat(),
            "price": listing["price"]
        },
        "$unset": {"on_sale": "", "listing_id": ""}}
    )
    
    if not transferred.matched_count:
        raise HTTPException(409, "plot_missing")
    # Если есть бизнес - передаём его тоже
    if listing.get("business"):
        plot_city_id = listing.get("city_id") or listing.get("island_id") or "ton_island"
        _biz_set = {
            "owner": buyer_id,
            "owner_wallet": current_user.wallet_address,
            "owner_username": buyer.get("username"),
            # Сбрасываем состояние "на продаже", иначе экономический тик
            # пропускает бизнес (см. background_tasks.py: status == "on_sale")
            # и купленный бизнес не производит и не потребляет ресурсы.
            "status": "active",
            "is_active": True,
            "work_status": "idle",
            "work_status_reason": None,
        }
        _biz_unset = {"on_sale": "", "listing_id": ""}
        # A seized business is sold "restored": durability back to full, seizure
        # flags cleared, idle timer reset (same visible result as a normal sale).
        if is_seized_listing:
            _biz_set.update({
                "durability": 100,
                "work_status": "idle",
                "work_status_reason": None,
                "is_active": True,
                "status": "active",
                "is_seized": False,
                "zero_durability_since": None,
            })
            _biz_unset.update({
                "seizure_reason": "", "seized_at": "", "seizure_price": "", "former_owner": "",
            })
        _biz_match_or = [
            {"city_id": plot_city_id, "plot_x": listing.get("x"), "plot_y": listing.get("y")},
            {"island_id": plot_city_id, "plot_x": listing.get("x"), "plot_y": listing.get("y")},
            {"city_id": plot_city_id, "x": listing.get("x"), "y": listing.get("y")},
            {"island_id": plot_city_id, "x": listing.get("x"), "y": listing.get("y")},
            {"plot_id": listing.get("plot_id")},
        ]
        if listing.get("business_id"):
            _biz_match_or.append({"id": listing.get("business_id")})
        business_filter = {"id": listing["business_id"]} if listing.get("business_id") else {"$or": _biz_match_or}
        if not is_seized_listing:
            business_filter.update(owner={"$in": owners}, listing_id=data.listing_id)
        moved_business = await db.businesses.update_one(
            business_filter,
            {"$set": _biz_set, "$unset": _biz_unset}
        )
        if not moved_business.matched_count:
            raise HTTPException(409, "business_missing")

    # Закрываем листинг
    await db.land_listings.update_one(
        {"id": data.listing_id},
        {"$set": {
            "status": "sold",
            "buyer_id": buyer_id,
            "buyer_username": buyer.get("username"),
            "sold_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    # Налог в казну
    await treasury.add(db, {"land_market_tax": seller_tax, "total_tax": seller_tax})
    try:
        import ledger as _ledger
        await _ledger.record(db, "land_market_tax", seller_tax, real_ton=split.real_fee, user_id=buyer_id, ref=data.listing_id)
    except Exception:
        if atomic.active():
            raise
        pass
    
    # Получаем city_name как строку (может быть объектом с en/ru)
    city_name_raw = listing.get("city_name", "GRAM Island")
    if isinstance(city_name_raw, dict):
        city_name_str = city_name_raw.get("ru") or city_name_raw.get("en") or "GRAM Island"
    else:
        city_name_str = city_name_raw or "GRAM Island"
    
    # Determine transaction type based on whether it has business
    tx_type_buyer = "business_purchase" if has_business else "land_purchase"
    tx_type_seller = "business_sale" if has_business else "land_sale"
    
    # Description with business name if applicable
    if has_business:
        business_name = listing.get("business", {}).get("name", "Бизнес")
        description_buyer = f"Покупка бизнеса «{business_name}» на {city_name_str}"
        description_seller = f"Продажа бизнеса «{business_name}» на {city_name_str}"
    else:
        description_buyer = f"Покупка участка [{listing.get('x','?')}, {listing.get('y','?')}] на {city_name_str}"
        description_seller = f"Продажа участка [{listing.get('x','?')}, {listing.get('y','?')}] на {city_name_str}"
    
    # Записываем транзакцию покупателя (отрицательная сумма - расход)
    tx = {
        "id": str(uuid.uuid4()),
        "type": tx_type_buyer,
        "business_id": listing.get("business_id"),
        "paid_real": _upd_buyer["from_real"], "paid_bonus": _upd_buyer["from_bonus"],
        "tax_real": split.real_fee, "tax_bonus": split.bonus_fee,
        **referral_purchase(_upd_buyer, "resale"),
        "user_id": buyer_id,
        "from_user_id": buyer_id,
        "to_user_id": seller_id,
        "from_address": current_user.wallet_address,
        "to_address": listing.get("seller_wallet"),
        "amount": -listing["price"],  # Negative - buyer spent money
        "amount_ton": listing["price"],
        "tax": seller_tax,
        "plot_id": listing.get("plot_id"),
        "city_id": listing.get("city_id"),
        "listing_id": data.listing_id,
        "description": description_buyer,
        "status": "completed",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.transactions.insert_one(tx)
    
    # Also create transaction for seller (положительная сумма - доход)
    seller_tx = {
        "id": str(uuid.uuid4()),
        "type": tx_type_seller,
        "user_id": seller_id,
        "from_user_id": buyer_id,
        "to_user_id": seller_id,
        "amount": seller_receives,  # Positive - seller received money
        "amount_ton": seller_receives,
        "seller_real": split.real, "seller_bonus": split.bonus, "seller_paid_to": split.paid_to,
        "tax": seller_tax,
        "plot_id": listing.get("plot_id"),
        "city_id": listing.get("city_id"),
        "listing_id": data.listing_id,
        "description": description_seller,
        "status": "completed",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.transactions.insert_one(seller_tx)
    
    logger.info(f"Land purchase: plot {listing.get('plot_id')} for {listing['price']} GRAM")
    
    return {
        "status": "purchased",
        "plot_id": listing.get("plot_id"),
        "city_name": city_name_str,
        "total_paid": listing["price"],
        "seller_received": seller_receives,
        "seller_net_after_credit": round(seller_receives - credit_total_deducted, 6),
        "credit_deducted": credit_total_deducted,
        "credit_details": credit_details,
        "tax": seller_tax,
        "has_business": listing.get("business") is not None,
        "new_balance": new_buyer_balance
    }

@api_router.delete("/market/land/listing/{listing_id}")
async def cancel_land_listing(listing_id: str, current_user: User = Depends(get_current_user)):
    return await atomic.once(db, "land_cancel", current_user.id, listing_id, {"listing": listing_id},
                             lambda store, op: _cancel_land(store, listing_id, current_user))


async def _cancel_land(db, listing_id, current_user):
    listing = await db.land_listings.find_one({"id": listing_id}, {"_id": 0})
    
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")

    # Seized businesses are force-listed by GRAM CITY — the (former) owner may
    # not delist them from anywhere. Only admin/support can return them.
    if listing.get("is_seized"):
        raise HTTPException(status_code=403, detail="SEIZED_CONTACT_SUPPORT")

    # Level-0 (застолблённый) lots are force-listed and cannot be delisted.
    if listing.get("is_zero_business") or listing.get("locked_delist"):
        raise HTTPException(status_code=403, detail="ZERO_BUSINESS_LOCKED")
    
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})   # by id: Telegram-only players have no wallet / email
    if not user:
        user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    
    user_id = user.get("id") if user else current_user.id
    
    # Проверяем владение по всем возможным идентификаторам
    seller_id = listing.get("seller_id")
    seller_wallet = listing.get("seller_wallet")
    seller_user_id = listing.get("seller_user_id")
    
    is_owner = (
        seller_id == user_id or 
        (current_user.wallet_address and seller_wallet == current_user.wallet_address) or
        (seller_user_id and seller_user_id == user_id) or
        (current_user.wallet_address and seller_id == current_user.wallet_address)
    )
    
    if not is_owner:
        raise HTTPException(status_code=403, detail="Not your listing")
    
    result = await db.land_listings.update_one(
        {"id": listing_id, "status": "active"},
        {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat()}}
    )
    
    if not result.modified_count:
        raise HTTPException(409, "listing_closed")
    # Remove on_sale mark from plot (works in db.plots and in GRAM Island cells)
    await db.plots.update_one(
        {"id": listing.get("plot_id"), "listing_id": listing_id},
        {"$unset": {"on_sale": "", "listing_id": ""}}
    )
    # Also clear it from the island cell, in case the plot lives only there
    listing_x = listing.get("x")
    listing_y = listing.get("y")
    listing_island_id = listing.get("city_id") or listing.get("island_id") or "ton_island"
    if listing_x is not None and listing_y is not None:
        await db.islands.update_one(
            {"id": listing_island_id, "cells": {"$elemMatch": {"x": listing_x, "y": listing_y, "listing_id": listing_id}}},
            {"$unset": {"cells.$.on_sale": "", "cells.$.listing_id": ""}}
        )
    
    # Remove on_sale mark from business if exists
    if listing.get("business"):
        # Try to find business by business_id first
        business_id = listing.get("business_id")
        if business_id:
            await db.businesses.update_one(
                {"id": business_id, "listing_id": listing_id},
                {"$unset": {"on_sale": "", "listing_id": ""}, "$set": {"status": "working"}}
            )
            # V6: resume previously paused alliance offers (only those paused for on_sale)
            await db.alliance_offers.update_many(
                {
                    "patron_business_id": business_id,
                    "status": "paused",
                    "paused_reason": "patron_on_sale",
                },
                {"$set": {"status": "open"}, "$unset": {"paused_reason": "", "paused_at": ""}}
            )
        else:
            # Fallback to coordinates
            plot_city_id = listing.get("city_id") or "ton_island"
            await db.businesses.update_one(
                {"listing_id": listing_id, "$or": [
                    {"city_id": plot_city_id, "x": listing.get("x"), "y": listing.get("y")},
                    {"island_id": plot_city_id, "x": listing.get("x"), "y": listing.get("y")}
                ]},
                {"$unset": {"on_sale": "", "listing_id": ""}, "$set": {"status": "working"}}
            )
    
    return {"status": "cancelled", "listing_id": listing_id}

@api_router.get("/market/land/my-listings")
async def get_my_land_listings(current_user: User = Depends(get_current_user)):
    """Получить свои листинги земли"""
    # Находим пользователя по разным идентификаторам
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})   # by id: Telegram-only players have no wallet / email
    if not user:
        user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    
    user_id = user.get("id") if user else current_user.id
    
    # Ищем листинги по всем возможным идентификаторам продавца
    or_conditions = [{"seller_id": user_id}]
    if current_user.wallet_address:
        or_conditions.append({"seller_id": owner_key(current_user)})
        or_conditions.append({"seller_wallet": current_user.wallet_address})
    if user and user.get("id"):
        or_conditions.append({"seller_user_id": user.get("id")})
    
    listings = await db.land_listings.find(
        {"$or": or_conditions},
        {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    await _enrich_seller_usernames(listings)
    
    return {"listings": listings}
