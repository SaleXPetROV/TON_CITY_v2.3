"""The resource market: lots, buying, settling a purchase."""
import uuid
import math
from typing import Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel

import quests as quest_engine
import market_maker
from core import market_commit, warehouse as warehouse_rules, atomic, treasury
from core.settlement import settle, credit_proceeds
from core.money import credit, number
from business_config import RESOURCE_TYPES, BUSINESSES, TIER3_BUFFS, get_warehouse_weight
from game_systems import resolve_business_buff
from core.helpers import resolve_owner_keys, owner_key, owner_businesses_query, find_user, nz_or, get_businesses_query
from core.credit_repayment import apply_credit_deduction
from api.access import get_current_user
from api.base import _trade_db, db, logger, manager
from api.business_sales import apply_referral_tax_split, get_business_sale_tax_rate
from api.catalog import (
    BUSINESS_TYPES, _insufficient_funds, _tat_live, bump_daily_trade, debit_user_split, get_user_identifiers,
)
from api.models import User
from api.my_businesses import _buff_value_for, get_user_active_buffs_all
from api.resource_trade import NO_BUSINESS_LOT_CAP, ResourceListingRequest, list_resource_for_sale

api_router = APIRouter(prefix="/api")


# ==================== MARKETPLACE ====================

class MarketListing(BaseModel):
    resource_type: str
    amount: float
    price_per_unit: float  # Цена устанавливается продавцом
    business_id: str

class BuyFromMarketRequest(BaseModel):
    listing_id: str
    amount: float
    request_id: str

async def _system_level0_price_ton(resource_type: str) -> float:
    """Fixed system price (TON/unit) for level-0 sellers — single rule in core/pricing.py."""
    from core.pricing import level0_price_ton
    return await level0_price_ton(db, resource_type)


@api_router.get("/market/level0-price/{resource_type}")
async def get_level0_price(resource_type: str, current_user: User = Depends(get_current_user)):
    """Return whether the current user is a level-0 seller and the fixed
    system price (in $CITY/unit) they must sell this resource at."""
    import zero_business as _zb
    ui = await get_user_identifiers(current_user)
    is_zero = await _zb.has_zero_business(db, ui["ids"]) if ui.get("ids") else False
    price_ton = await _system_level0_price_ton(resource_type)
    return {"is_level0_seller": bool(is_zero), "price_ton": price_ton,
            "price_city": round(price_ton * 1000.0, 2)}


@api_router.post("/market/list")
async def create_market_listing(data: MarketListing, current_user: User = Depends(get_current_user)):
    """Выставить ресурсы на продажу с собственной ценой"""
    # Tutorial-reward variants (e.g. `neuro_core_tutorial`) are not sellable
    if isinstance(data.resource_type, str) and data.resource_type.endswith("_tutorial"):
        raise HTTPException(
            status_code=400,
            detail="Этот ресурс получен за обучение и не подлежит продаже",
        )
    # Проверяем что бизнес принадлежит пользователю
    business = await db.businesses.find_one({"id": data.business_id}, {"_id": 0})
    
    # Get user from database
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})   # by id: Telegram-only players have no wallet / email
    
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    user_id = user.get("id", str(user.get("_id")))
    
    # Check business ownership by user_id or wallet
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    
    if business["owner"] != user_id and business["owner"] != current_user.wallet_address:
        raise HTTPException(status_code=403, detail="Not your business")
    
    # Use BUSINESSES config from business_config.py (not BUSINESS_TYPES)
    bt = BUSINESSES.get(business["business_type"], {})
    business_produces = bt.get("produces")
    
    # If not in BUSINESSES, check BUSINESS_TYPES as fallback
    if not bt:
        bt = BUSINESS_TYPES.get(business["business_type"], {})
        business_produces = bt.get("produces")
    
    if business_produces != data.resource_type:
        raise HTTPException(status_code=400, detail=f"This business doesn't produce {data.resource_type}. It produces: {business_produces}")
    
    if not data.amount.is_integer() or data.amount <= 0:
        raise HTTPException(422, "Количество должно быть целым")
    return await list_resource_for_sale(ResourceListingRequest(
        resource_type=data.resource_type, amount=int(data.amount), price_per_unit=data.price_per_unit), current_user)


async def _enrich_seller_usernames(listings, id_field: str = "seller_id", name_field: str = "seller_username"):
    """Resolve the *current* username from the users collection for denormalized
    listing records, so a user who renames themselves in Settings always shows
    their latest name on the marketplace / trading pages."""
    if not listings:
        return listings
    ids = list({l.get(id_field) for l in listings if l.get(id_field)})
    if not ids:
        return listings
    names = {}
    async for u in db.users.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "username": 1, "display_name": 1}):
        nm = u.get("username") or u.get("display_name")
        if nm:
            names[u["id"]] = nm
    for l in listings:
        nm = names.get(l.get(id_field))
        if nm:
            l[name_field] = nm
    return listings


@api_router.get("/market/listings")
async def get_market_listings(resource_type: str = None, sort_by: str = "price"):
    """Получить все активные предложения на рынке (скрываем туториальные лоты)"""
    query = {"status": "active", "tutorial": {"$ne": True}}
    if resource_type:
        query["resource_type"] = resource_type
    
    sort_field = "price_per_unit" if sort_by == "price" else "created_at"
    sort_order = 1 if sort_by == "price" else -1
    
    listings = await db.market_listings.find(query, {"_id": 0}).sort(sort_field, sort_order).to_list(100)
    await _enrich_seller_usernames(listings)
    
    return {"listings": listings, "total": len(listings)}

async def _get_buyer_free_warehouse(buyer: dict) -> int:
    """Free weighted warehouse space of a player (core/warehouse.py rule)."""
    if not buyer:
        return 0
    return (await warehouse_rules.user_warehouse(db, buyer))["free"]


def market_analytics_city_id() -> str:
    return "CITY_MARKET"


async def _notify_after_commit(fn, *args, **kwargs):
    if atomic.active():
        atomic.later(fn, *args, **kwargs)
    else:
        await fn(*args, **kwargs)


async def _settle_market_purchase(listing: dict, buyer: dict, buyer_id: str, buyer_filter: dict, amount: int,
                                  total_cost: float, _mkt_upd: dict, stock_after: Optional[dict], *,
                                  buyer_wallet: Optional[str] = None, listing_id: Optional[str] = None,
                                  operation_id: Optional[str] = None) -> dict:
    """Everything after the buyer has paid for `amount` units of a player's lot: the buyer gets the units, the seller
    gets the money after the tier tax and his buffs (bonus / real by his business level), B2B yield, credit
    repayment, tax haven, referral split, treasury tax + ledger, history, analytics, quests, the City Market's
    bookkeeping, partner tasks and the seller's notice. Shared by «Купить лот» (/market/buy) and the order book
    (spot_market.py). `total_cost` is what the buyer paid in TON (units × the lot's price); `_mkt_upd` = {from_real,
    from_bonus} of that payment; `stock_after` = the lot after the units were taken (None: the caller updates it)."""
    db = _trade_db()
    listing_id = listing_id or listing.get("id")
    # Налог с продавца — по тиру ресурса (Tier1→small_business_tax, Tier2→medium, Tier3→large)
    tax_settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    resource_info = RESOURCE_TYPES.get(listing.get("resource_type", ""), {})
    resource_tier = resource_info.get("tier", 1)
    tax_rate = await get_business_sale_tax_rate(tax_settings, resource_tier)
    # Seller buffs: Оффшорная зона (patron, trade_tax_reduction, additive pp) +
    # Лицензия оптовика (resource, trade_fee_multiplier, multiplicative).
    # Offshore zone subtracts percentage points from tax_rate; license multiplies the remaining tax.
    seller_buffs_all = await get_user_active_buffs_all(listing["seller_id"])
    tax_reduction = _buff_value_for(seller_buffs_all, "trade_tax_reduction", 0.0)
    license_mult = _buff_value_for(seller_buffs_all, "trade_fee_multiplier", 1.0)
    effective_tax_rate = max(0.0, tax_rate - tax_reduction)
    fee_rate = min(number(1), number(effective_tax_rate) * number(license_mult))
    seller_receives = number(total_cost) * (1 - fee_rate)
    
    # Find seller for balance update
    seller_filter = {"id": listing["seller_id"]}
    if listing.get("seller_email"):
        seller_filter = {"email": listing["seller_email"]}

    
    # The seller eligibility rule may restrict proceeds to bonus. It never unlocks bonus as real.
    # Owner's rule: a seller without a business or with a level-0 (free) one is paid on the bonus balance; the
    # buyer's real part is then booked to the City treasury (C9). A level 1+ seller gets what the buyer paid with.
    import zero_business as _zb
    from core.settlement import book_converted_real
    _seller_ids = {listing.get("seller_id"), listing.get("seller_user_id"), listing.get("seller_email"), listing.get("seller_wallet")}
    platform_seller = listing.get("seller_id") in (market_maker.CITY_MARKET_ID, "BOT_ADMIN")
    bonus_only = False if platform_seller else await _zb.seller_paid_in_bonus(db, _seller_ids)
    fill_op = operation_id or str(uuid.uuid4())       # one primary posting per fill (ledger.record is idempotent)
    if operation_id:
        # Store the scoring policy with the trade. The settlement transaction supplies the actual real amount.
        import season as _season
        evidence = {"tx_type": "market_purchase", "status": "completed", "paid_real": total_cost,
                    "buyer_id": buyer_id, "seller_id": listing["seller_id"], "resource_type": listing["resource_type"],
                    "created_at": datetime.now(timezone.utc).isoformat()}
        await _season.on_market(db, evidence)
        result, _mkt_upd, split = await market_commit.purchase(
            db, operation_id, listing, buyer, amount, total_cost, seller_receives, bonus_only, evidence.get("season_trade"))
        if not split:
            return result
        seller_filter = {"id": listing["seller_id"]}
    else:  # order book already holds the stock and funds
        split = settle(_mkt_upd, seller_receives, bonus_only=bonus_only)
        moved = await db.users.update_one(buyer_filter, {"$inc": {f"resources.{listing['resource_type']}": amount}})
        if not moved.matched_count:
            raise HTTPException(409, "buyer_missing")
        if split.proceeds and not platform_seller:
            if not await credit_proceeds(db, seller_filter, split):
                raise HTTPException(409, "seller_missing")
    # Money no player receives is booked once: the City Market's net (L3) or the converted real part (C9).
    _book_note = f"{amount} {listing.get('resource_type', '')}"
    if platform_seller:
        await book_converted_real(db, fill_op, buyer_id, split, reference=listing_id, note=_book_note,
                                  kind="city_market_sale")
    elif split.converted_real:
        await book_converted_real(db, fill_op, buyer_id, split, reference=listing_id, note=_book_note)
    seller_receives, seller_tax = split.proceeds, split.fee

    # === CREDIT REPAYMENT: withhold seller's configured % per active credit ===
    # Runs *after* the seller is credited so we work off the post-tax income.
    seller_id_for_credit = listing.get("seller_id") or listing.get("seller_user_id")
    credit_total_deducted, credit_details = await apply_credit_deduction(
        db,
        seller_id_for_credit,
        split.real,
        seller_wallet=listing.get("seller_wallet"),
        source="resource_sale",
        context={
            "listing_id": listing_id,
            "resource": listing.get("resource_type"),
            "sale_amount_units": amount,
            "sale_amount_ton": seller_receives,
        },
    )
    
    # === ALLIANCE: Tax Haven (10% of seller's TON income to patron) ===
    try:
        seller_user = await db.users.find_one(seller_filter, {"_id": 0, "id": 1, "balance_ton": 1})
        if seller_user:
            seller_uid = seller_user.get("id", "")
            # Check if seller's business has an active tax_haven contract
            seller_biz = await db.businesses.find_one({"id": listing.get("business_id")}, {"_id": 0})
            if seller_biz and seller_biz.get("contract_id"):
                active_contract = await db.contracts.find_one(
                    {"id": seller_biz["contract_id"], "status": "active", "type": "tax_haven"},
                    {"_id": 0}
                )
                if active_contract:
                    # Frozen tax rate (fix #8); fallback to 10% for legacy contracts
                    rate = float(active_contract.get("tax_rate", 0.10) or 0.10)
                    patron_share = float(credit(max(0, split.real - credit_total_deducted) * rate))
                    # Fix #9: cap to available balance so we never push seller below 0
                    available = float(seller_user.get("balance_ton", 0) or 0)
                    if patron_share > available:
                        patron_share = round(max(0.0, available), 6)
                    if patron_share > 0:
                        patron_id = active_contract.get("patron_id")
                        # Deduct from seller, add to patron
                        levy = await debit_user_split(seller_filter, patron_share, use_bonus=False)
                        if not levy["ok"]:
                            raise ValueError("patron_funds_unavailable")
                        await db.users.update_one(
                            {"$or": [{"id": patron_id}, {"wallet_address": patron_id}]},
                            {"$inc": {"balance_ton": patron_share}}
                        )
                        # Fix #6: keep patron-income stats consistent
                        await db.contracts.update_one(
                            {"id": active_contract["id"]},
                            {"$inc": {"total_patron_income": patron_share}}
                        )
                        # Tx-history: log both legs (vassal -> patron) so the contract
                        # cashflow shows up in /api/transactions for both parties.
                        try:
                            now_iso = datetime.now(timezone.utc).isoformat()
                            patron_username = active_contract.get("patron_username") or ""
                            seller_username = seller_user.get("username") or ""
                            base = {
                                "contract_id": active_contract["id"],
                                "contract_type": "tax_haven",
                                "contract_rate": rate,
                                "listing_id": listing.get("id"),
                                "resource_type": listing.get("resource_type"),
                                "amount_resource": amount,
                                "sale_total_ton": seller_receives,
                                "created_at": now_iso,
                            }
                            await db.transactions.insert_one({
                                **base,
                                "id": str(uuid.uuid4()),
                                "user_id": seller_uid,
                                "type": "contract_payment_out",
                                "tx_type": "contract_payment_out",
                                "amount_ton": -patron_share,
                                "counterparty_id": patron_id,
                                "counterparty_username": patron_username,
                                "description": f"Налоговая Гавань: −{round(patron_share*1000, 2)} $CITY → {patron_username or 'patron'}",
                            })
                            await db.transactions.insert_one({
                                **base,
                                "id": str(uuid.uuid4()),
                                "user_id": patron_id,
                                "type": "contract_payment_in",
                                "tx_type": "contract_payment_in",
                                "amount_ton": patron_share,
                                "counterparty_id": seller_uid,
                                "counterparty_username": seller_username,
                                "description": f"Налоговая Гавань: +{round(patron_share*1000, 2)} $CITY от {seller_username or 'vassal'}",
                            })
                        except Exception as _tx_e:
                            if atomic.active():
                                raise
                            logger.warning(f"tax_haven tx-history insert failed: {_tx_e}")
    except Exception as e:
        if atomic.active():
            raise
        logger.error(f"Tax haven processing error: {e}")
    
    # Обновляем листинг — количество уже списано атомарно выше (stock_after).
    # Закрываем листинг, если он опустел, иначе пересчитываем total_price.
    if stock_after is None:
        pass                                            # the caller (the order book) keeps the lot itself
    elif stock_after.get("amount", 0) <= 0:
        await db.market_listings.update_one(
            {"id": listing_id},
            {"$set": {"status": "sold", "sold_at": datetime.now(timezone.utc).isoformat()}}
        )
    else:
        await db.market_listings.update_one(
            {"id": listing_id},
            {"$set": {"total_price": stock_after["amount"] * listing["price_per_unit"]}}
        )
    
    # === REFERRAL SPLIT: divert 5% of the real-funded part to seller's referrer (if any) ===
    # Destination (real vs bonus balance) depends on the level of the seller's
    # SOURCE business (the one whose resource is sold) — see apply_referral_tax_split.
    _seller_ref_doc = await db.users.find_one(seller_filter, {"_id": 0, "id": 1, "referrerId": 1, "username": 1})
    real_tax, referral_amount, referrer_id, ref_to_bonus = await apply_referral_tax_split(
        _seller_ref_doc, _mkt_upd["from_real"], split.real_fee, listing.get("business_id"), force_bonus=bonus_only)
    if real_tax and _seller_ref_doc and not bonus_only:   # a bonus-only sale creates no real partner income
        from b2b_partners import credit_yield
        await credit_yield(db, _seller_ref_doc["id"], split.real, real_tax, buyer_id, ref=fill_op)
    admin_tax = round(real_tax + split.bonus_fee, 6)
    if referral_amount > 0 and referrer_id:
        # Track how much this seller contributed to their referrer (for the list UI).
        await db.users.update_one(seller_filter, {"$inc": {"contributedToReferrer": referral_amount}})
        _bal_ru = "бонусный баланс" if ref_to_bonus else "реальный баланс"
        try:
            await db.transactions.insert_one({
                "id": str(uuid.uuid4()),
                "tx_type": "referral_income",
                "type": "referral_income",
                "user_id": referrer_id,
                "amount_ton": referral_amount,
                "to_balance": "bonus" if ref_to_bonus else "real",
                "counterparty_id": (_seller_ref_doc or {}).get("id"),
                "counterparty_username": (_seller_ref_doc or {}).get("username", ""),
                "description": f"Реферальный доход: +{round(referral_amount * 1000, 2)} $CITY от {(_seller_ref_doc or {}).get('username', '')} (на {_bal_ru})",
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        except Exception as _re:
            if atomic.active():
                raise
            logger.warning(f"referral tx insert failed: {_re}")

    try:
        import ledger as _ledger
        await _ledger.record(db, "market_tax", admin_tax, real_ton=real_tax, user_id=buyer_id, ref=fill_op,
                             operation_id=fill_op, note=f"{amount} {listing.get('resource_type', '')}",
                             breakdown={"gross": total_cost, "funded_real": _mkt_upd["from_real"],
                                        "real_fee": split.real_fee, "bonus_fee": split.bonus_fee,
                                        "commission": referral_amount, "referrer": referrer_id,
                                        "destination": "bonus" if ref_to_bonus else "real"})
    except Exception:
        if atomic.active():
            raise
        pass
    # Налог в казну (за вычетом реферальной доли).
    # Также пишем в resource_sales_tax / resource_sales_count — именно эти поля
    # читает админ-аналитика ("Налоги с продажи ресурсов").
    await treasury.add(db, {
        "market_tax": admin_tax,
        "resource_sales_tax": admin_tax,
        "resource_sales_count": 1,
        "total_tax": admin_tax,
    })
    
    # Записываем транзакцию (buyer_id/seller_id always set so history endpoint matches
    # both email- and wallet-authenticated users).
    seller_net_after_credit = round(seller_receives - credit_total_deducted, 6)
    if not operation_id:
        tx = market_commit.receipt(listing, buyer_id, buyer_wallet, amount, total_cost, _mkt_upd, split, fill_op)
        tx.update(credit_deducted=credit_total_deducted, seller_net_after_credit=seller_net_after_credit)
        if not listing.get("tutorial"):
            try:
                import season as _season
                await _season.on_market(db, tx)
            except Exception:
                if atomic.active():
                    raise
                logger.exception("Season evidence unavailable for receipt %s", tx["id"])
        await db.transactions.insert_one(tx)
    if not listing.get("tutorial"):
        try:
            import market_analytics as _mka
            await _mka.record_trade(
                db, resource=listing["resource_type"], units=amount, total_ton=total_cost,
                source="city_sell" if listing.get("seller_id") == market_maker.CITY_MARKET_ID else "p2p",
                buyer_id=buyer_id, buyer_name=buyer.get("username") or "", seller_id=listing.get("seller_id"),
                seller_name=listing.get("seller_username") or "", ref=listing_id)
        except Exception as _mka_e:
            logger.debug(f"market_trades: {_mka_e}")
    
    logger.info(f"Market purchase: {amount} {listing['resource_type']} for {total_cost} GRAM")
    # Daily activity: buyer bought units (seller is credited at listing time).
    await bump_daily_trade(buyer_id, bought=amount)
    atomic.later(quest_engine.fire_sale, listing.get("seller_id"), buyer_id, amount, ton=total_cost, earned=seller_receives)
    if listing.get("seller_id") == market_maker.CITY_MARKET_ID:
        try:
            await market_maker.on_player_bought(db, listing, amount, total_cost, buyer_id)
        except Exception as _mm_e:
            if atomic.active():
                raise
            logger.warning(f"city market sell bookkeeping failed: {_mm_e}")
    
    # Partner task tracking: a P2P market purchase may complete partner conditions.
    try:
        from routes.partner_programs import check_partner_conditions
        await _notify_after_commit(check_partner_conditions, db, buyer_id)
    except Exception as _e:
        logger.debug(f"check_partner_conditions (market purchase) failed: {_e}")
    
    # Notify seller (a buyer just took their resources): «@name bought …», in the seller's language
    try:
        from core.sale_notify import notify_sale
        seller_doc = await find_user(db, listing.get("seller_id"))
        if seller_doc:
            await _notify_after_commit(notify_sale,
                db, seller_doc, city=False, buyer_name=buyer.get("username") or buyer.get("display_name"),
                amount=amount, resource=listing["resource_type"], gross_ton=total_cost,
                net_ton=seller_net_after_credit, credit_ton=credit_total_deducted, to_bonus=split.paid_to == "bonus",
                payload={"received_city": round(seller_net_after_credit * 1000, 2), "seller_paid_to": split.paid_to,
                         "credit_deducted_ton": credit_total_deducted,
                         "credit_deducted_city": round(credit_total_deducted * 1000, 2), "tax_ton": seller_tax},
            )
    except Exception as _e:
        logger.warning(f"market_purchase seller-notify failed: {_e}")
    
    try:                                          # the order book's trade tape (spot_market.py reads it)
        import spot_market as _spot
        await _spot.record_trade(db, listing, buyer_id, amount, total_cost)
    except Exception as _tt_e:
        logger.debug(f"trade tape: {_tt_e}")
    if operation_id:
        result.update(credit_deducted=credit_total_deducted, seller_net_after_credit=seller_net_after_credit,
                      credit_details=credit_details, post_sale="processed")
        await db.transactions.update_one({"_id": operation_id}, {"$set": {
            "credit_deducted": credit_total_deducted, "seller_net_after_credit": seller_net_after_credit,
            "buyer_receipt": result}})
        return result
    return {"seller_receives": seller_receives, "seller_tax": seller_tax, "credit_total_deducted": credit_total_deducted,
            "credit_details": credit_details}


@api_router.post("/market/buy")
async def buy_from_market(data: BuyFromMarketRequest, current_user: User = Depends(get_current_user)):
    """Купить ресурсы с рынка"""
    op = market_commit.operation(current_user.id, data.request_id)
    previous = await market_commit.previous(db, op, data.listing_id, data.amount)
    if previous:
        return previous
    try:
        return await _buy_once(data, current_user, op)
    except Exception:
        committed = await market_commit.previous(db, op, data.listing_id, data.amount)
        if not committed:
            raise
        return committed


async def _buy_once(data, current_user, op):
    db = _trade_db()
    listing = await db.market_listings.find_one({"id": data.listing_id, "status": "active"}, {"_id": 0})
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found or no longer active")

    # Get buyer from database
    buyer = await db.users.find_one({"id": current_user.id}, {"_id": 0})   # by id: Telegram-only players have no wallet / email
    
    if not buyer:
        raise HTTPException(status_code=404, detail="Buyer not found")
    
    buyer_id = buyer.get("id", str(buyer.get("_id")))

    # P2P read-only gate (spec §2): resources can only be VIEWED until the user
    # owns at least one real business. Then buying unlocks.
    _buyer_keys = {buyer.get("id"), buyer.get("wallet_address"), buyer.get("email")}
    _buyer_keys.discard(None)
    _owns_real = await db.businesses.count_documents({**get_businesses_query(_buyer_keys), "is_trial": {"$ne": True}}) if _buyer_keys else 0
    if _owns_real == 0:
        raise HTTPException(status_code=403, detail="Рынок ресурсов пока доступен только для просмотра. Купите бизнес, чтобы покупать ресурсы.")

    # Check not buying own listing
    # (an empty email must not match an empty email: a Telegram-only buyer has none, nor do City Market lots)
    if listing["seller_id"] == buyer_id or (buyer.get("email") and listing.get("seller_email") == buyer.get("email")):
        raise HTTPException(status_code=400, detail="Cannot buy your own listing")
    
    if data.amount > listing["amount"]:
        raise HTTPException(status_code=409, detail="RESOURCE_UNAVAILABLE")
    
    # every tier is bought per unit (whole units)
    resource_type = listing.get("resource_type", "")
    if int(data.amount) != data.amount or data.amount <= 0:
        raise HTTPException(status_code=400, detail="Количество — целое число штук")

    # Warehouse capacity check (weighted) — buyer must have enough free space.
    buyer_free_units = await _get_buyer_free_warehouse(buyer)
    weight_per_unit = get_warehouse_weight(resource_type)
    needed_weight = int(data.amount) * weight_per_unit
    if needed_weight > buyer_free_units:
        max_buyable = buyer_free_units // weight_per_unit if weight_per_unit > 0 else 0
        raise HTTPException(
            status_code=400,
            detail=(
                f"Недостаточно места на складе. Свободно: {buyer_free_units} слотов, "
                f"нужно: {needed_weight}. Можно купить максимум: {max_buyable}"
            ),
        )

    if listing.get("tutorial"):
        raise HTTPException(409, "tutorial_listing")
    await market_commit.validate_price(db, resource_type, listing["price_per_unit"])
    total_cost = float(number(data.amount) * number(listing["price_per_unit"]))

    # Проверяем доступные средства с учётом тендеров.
    if (await _tat_live(buyer)) + 1e-9 < total_cost:
        raise await _insufficient_funds(buyer, total_cost)
    
    return await atomic.run(db, lambda _: _settle_market_purchase(
        listing, buyer, buyer_id, {"id": buyer_id}, int(data.amount), total_cost, None, None,
        buyer_wallet=current_user.wallet_address, listing_id=data.listing_id, operation_id=op))


@api_router.delete("/market/listing/{listing_id}")
async def cancel_market_listing(listing_id: str, current_user: User = Depends(get_current_user)):
    from core.lot_returns import cancel
    receipt, _ = await cancel(db, listing_id, current_user.id)
    return {"status": "cancelled", "listing_id": listing_id, "returned": receipt["amount"]}


@api_router.get("/market/my-listings")
async def get_my_listings(current_user: User = Depends(get_current_user)):
    """Получить свои листинги + лимит слотов (для UI)."""
    # Search by user_id or email
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})   # by id: Telegram-only players have no wallet / email
    
    if not user:
        return {"listings": [], "slot_info": {"used": 0, "max": 0, "business_count": 0, "trade_attache_bonus": 0}}
    
    user_id = user.get("id", str(user.get("_id")))
    
    listings = await db.market_listings.find(
        {"$or": nz_or([{"seller_id": user_id}, {"seller_id": owner_key(current_user)}, {"seller_email": user.get("email")}]), "status": "active"},
        {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    await _enrich_seller_usernames(listings)

    # Slot calculation matches /market/list-resource enforcement.
    # v2.2: tutorial-flagged businesses do NOT count toward the slot limit —
    # they are fake placeholders created via /api/tutorial/fake-buy-plot. A
    # user with 0 real businesses must see "0/0" slots (not "0/1") unless they
    # are currently on the tutorial `create_lot` step, in which case we grant
    # exactly one slot so the tutorial flow works.
    _list_owner_keys = await resolve_owner_keys(db, user_id)
    user_businesses = await db.businesses.find(
        owner_businesses_query(_list_owner_keys),
        {"_id": 0, "id": 1, "patron_id": 1, "contract_id": 1, "contract_buff": 1, "tutorial": 1},
    ).to_list(100)
    real_businesses = [b for b in user_businesses if not b.get("tutorial")]
    business_count = len(real_businesses)
    trade_attache_bonus = 0
    for biz in real_businesses:
        contract_doc = None
        if biz.get("contract_id"):
            contract_doc = await db.contracts.find_one(
                {"id": biz["contract_id"], "status": "active"}, {"_id": 0}
            )
        patron_doc = None
        if biz.get("patron_id"):
            patron_doc = await db.businesses.find_one({"id": biz["patron_id"]}, {"_id": 0})
        buff = resolve_business_buff(biz, contract_doc, patron_doc)
        if buff and buff.get("id") == "trade_attache":
            trade_attache_bonus += 1
    max_listings = business_count + trade_attache_bonus
    # Tutorial override: while on `create_lot` step, force max to at least 1.
    if user.get("tutorial_active") and user.get("tutorial_current_step") == "create_lot":
        max_listings = max(1, max_listings)
    # No-business players get exactly 1 selling slot (sell from personal warehouse).
    if max_listings < 1:
        max_listings = 1

    # «Выкуп городом через N мин»: will the City Market buy each lot, and when (market_maker.seller_hints)
    try:
        _hints = await market_maker.seller_hints(db, user, listings)
        _now_dt = datetime.now(timezone.utc)
        for _l in listings:
            _h = _hints.get(_l.get("id"))
            if not _h:
                continue
            if _h.get("state") == "wait" and _h.get("eta_min") is not None:
                _secs = _h.get("eta_sec") if _h.get("eta_sec") is not None else int(_h["eta_min"]) * 60
                _h["eta_at"] = (_now_dt + timedelta(seconds=int(_secs))).isoformat()
            _l["city_buyout"] = _h
    except Exception as _he:
        logger.warning(f"my-listings city buyout hints failed: {_he}")

    return {
        "listings": listings,
        "slot_info": {
            "used": len(listings),
            "max": max_listings,
            "business_count": business_count,
            "trade_attache_bonus": trade_attache_bonus,
            # no business → at most this many units in one lot (list-resource / edit enforce it)
            "lot_cap": NO_BUSINESS_LOT_CAP if business_count == 0 else None,
        },
    }


@api_router.get("/my/warehouse-value")
async def get_my_warehouse_value(current_user: User = Depends(get_current_user)):
    """Estimated value of the player's warehouse at the price the City would pay for each resource:
    a level-0 seller — the fixed system price of their lots (core/pricing), a level 1+ seller — the City
    Market buy price. Value = units × that price, per resource and in total ($CITY, before tax)."""
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    if not user:
        return {"basis": "level0", "total_city": 0, "items": {}}
    from core.pricing import level0_price_ton
    import zero_business as _zb
    # by the seller's business, not by the payout asset: the City pays everyone bonus now
    level0 = await _zb.seller_paid_in_bonus(db, _zb.user_identifiers(user))
    cfg = await market_maker.get_config(db)
    items, total = {}, 0.0
    for res, amount in (user.get("resources") or {}).items():
        try:
            units = float(amount or 0)
        except (TypeError, ValueError):
            continue
        if units < 1 or str(res).endswith("_tutorial") or res not in RESOURCE_TYPES:
            continue
        units = math.floor(units)
        if level0:
            unit_city = round((await level0_price_ton(db, res)) * 1000.0, 4)
        else:
            unit_city = market_maker.prices_city(cfg, res)[0]
        value = round(units * unit_city, 2)
        items[res] = {"units": units, "unit_city": unit_city, "value_city": value}
        total += value
    return {"basis": "level0" if level0 else "city_market", "total_city": round(total, 2), "items": items}


@api_router.get("/tier3/buffs")
async def get_tier3_buffs():
    """Get list of all available Tier 3 patron buffs"""
    return {"buffs": list(TIER3_BUFFS.values())}


@api_router.post("/business/{business_id}/set-buff")
async def set_business_buff(business_id: str, request: Request, current_user: User = Depends(get_current_user)):
    """Select a buff for a Tier 3 business to grant to vassals"""
    data = await request.json()
    ui = await get_user_identifiers(current_user)
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    
    # Verify ownership
    if business.get("owner") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Not your business")
    
    # Verify Tier 3
    biz_config = BUSINESSES.get(business.get("business_type"), {})
    if biz_config.get("tier", 1) != 3:
        raise HTTPException(status_code=400, detail="Only Tier 3 businesses can grant buffs")
    
    buff_id = data.get("buff_id")
    if buff_id not in TIER3_BUFFS:
        raise HTTPException(status_code=400, detail="Invalid buff ID")
    
    await db.businesses.update_one(
        {"id": business_id},
        {"$set": {"patron_buff": buff_id}}
    )
    
    # Notify all vassals (and the patron itself) so the UI auto-refreshes
    # without needing the «обновить информацию» button. We push via WebSocket
    # to the patron owner + every vassal owner; clients handle the message
    # by reloading their `/api/my/businesses` view.
    try:
        buff_data = TIER3_BUFFS[buff_id]
        # Patron owner — refresh so the chosen buff card updates instantly
        patron_owner = business.get("owner")
        recipients = set()
        if patron_owner:
            recipients.add(patron_owner)
        # Find all vassals (any business with this patron_id) — broadcast to their owners
        async for v in db.businesses.find({"patron_id": business_id}, {"_id": 0, "owner": 1}):
            if v.get("owner"):
                recipients.add(v["owner"])
        msg = {
            "type": "patron_buff_changed",
            "patron_business_id": business_id,
            "buff": {
                "id": buff_data.get("id"),
                "name": buff_data.get("name"),
                "icon": buff_data.get("icon"),
                "description": buff_data.get("description"),
                "effect": buff_data.get("effect"),
            },
        }
        for uid in recipients:
            try:
                await manager.send_personal(msg, uid)
            except Exception:
                pass
        # Persistent notification for vassal owners (so they see something
        # even if WS is offline at the moment)
        async for v in db.businesses.find({"patron_id": business_id}, {"_id": 0, "owner": 1}):
            uid = v.get("owner")
            if not uid or uid == patron_owner:
                continue
            try:
                from core.notify import notify_user as _nu_pb
                _buff_txt = f"{buff_data.get('icon','')} {buff_data.get('name','')} — {buff_data.get('description','')}"
                await _nu_pb(db, uid, title="Патрон обновил бафф", message=_buff_txt,
                             type_key="patron_buff_update", priority="info",
                             i18n_key="patron_buff_update", i18n_vars={"buff": _buff_txt})
            except Exception:
                pass
    except Exception as e:
        logger.warning(f"patron_buff_changed broadcast error: {e}")
    
    return {"success": True, "buff": TIER3_BUFFS[buff_id]}


@api_router.get("/business/{business_id}/vassals")
async def get_business_vassals(business_id: str, current_user: User = Depends(get_current_user)):
    """Get list of vassals for a Tier 3 patron business"""
    ui = await get_user_identifiers(current_user)
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Business not found")
    if business.get("owner") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Not your business")
    
    # Find all businesses with this patron
    vassal_businesses = await db.businesses.find(
        {"patron_id": business_id}, {"_id": 0}
    ).to_list(100)
    
    # Group by owner
    owner_ids = list(set(b["owner"] for b in vassal_businesses))
    users = await db.users.find(
        {"$or": [{"id": {"$in": owner_ids}}, {"wallet_address": {"$in": owner_ids}}]},
        {"_id": 0, "id": 1, "username": 1, "avatar": 1, "wallet_address": 1}
    ).to_list(100)
    users_map = {u.get("id", u.get("wallet_address")): u for u in users}
    
    result = []
    for b in vassal_businesses:
        owner = users_map.get(b["owner"], {})
        biz_config = BUSINESSES.get(b.get("business_type"), {})
        result.append({
            "business_id": b["id"],
            "business_type": b.get("business_type"),
            "business_name": biz_config.get("name", {}),
            "business_icon": biz_config.get("icon", "🏢"),
            "business_tier": biz_config.get("tier", 1),
            "owner_id": b["owner"],
            "owner_username": owner.get("username", "Unknown"),
            "owner_avatar": owner.get("avatar"),
        })
    
    return {"vassals": result, "count": len(result)}
