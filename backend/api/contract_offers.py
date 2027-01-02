"""Hiding contracts and answering an offer with a counter-offer."""
import uuid
from typing import Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from business_config import BUSINESSES, TIER3_BUFFS
from api.access import get_current_user
from api.alliances import CONTRACT_TYPES
from api.base import db, logger
from api.catalog import get_user_identifiers
from api.marketplace import _enrich_seller_usernames
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== HIDE OFFERS/CONTRACTS ====================

@api_router.post("/alliances/hide/{offer_id}")
async def hide_alliance_offer(offer_id: str, current_user: User = Depends(get_current_user)):
    """Hide an alliance offer for current user"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401)
    user_id = ui["primary_id"]
    await db.users.update_one(
        {"id": user_id},
        {"$addToSet": {"hidden_offers": offer_id}}
    )
    return {"success": True, "message": "Оффер скрыт"}


@api_router.post("/contracts/hide/{contract_id}")
async def hide_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Hide a contract proposal for current user"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401)
    user_id = ui["primary_id"]
    await db.users.update_one(
        {"id": user_id},
        {"$addToSet": {"hidden_contracts": contract_id}}
    )
    return {"success": True, "message": "Контракт скрыт"}


@api_router.get("/alliances/offers")
async def list_alliance_offers_v2(current_user: User = Depends(get_current_user)):
    """List actual open patron offers from OTHER players, excluding hidden / already-accepted."""
    ui = await get_user_identifiers(current_user)
    user_ids = list(ui["ids"])

    user_doc = ui["user"] or {}
    hidden = set(user_doc.get("hidden_offers", []))

    # Offers user is already in active contract for (any business of his)
    my_active_contracts = await db.contracts.find(
        {"vassal_id": {"$in": user_ids}, "status": {"$in": ["active", "proposed"]}, "from_offer_id": {"$exists": True, "$ne": None}},
        {"_id": 0, "from_offer_id": 1, "vassal_business_id": 1}
    ).to_list(500)
    # Map offer_id -> set of vassal_business_ids that already accepted
    accepted_offer_biz = {}
    for c in my_active_contracts:
        oid = c.get("from_offer_id")
        if oid:
            accepted_offer_biz.setdefault(oid, set()).add(c.get("vassal_business_id"))

    # Number of user's businesses (Tier 1+ only — businesses can be vassal)
    my_businesses_count = await db.businesses.count_documents({"owner": {"$in": user_ids}})

    offers = await db.alliance_offers.find(
        {"status": "open", "patron_id": {"$nin": user_ids}},
        {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    visible = []
    for o in offers:
        if o.get("id") in hidden:
            continue
        # Hide offer if ALL of user's businesses already accepted this offer
        accepted_count_for_offer = len(accepted_offer_biz.get(o.get("id"), set()))
        if my_businesses_count > 0 and accepted_count_for_offer >= my_businesses_count:
            continue
        if "cancel_fee_city" not in o:
            o["cancel_fee_city"] = int(o.get("duration_days", 30)) * 100
        o.pop("penalty_city", None)
        o["acceptances_count"] = o.get("acceptances_count", 0)
        # Pass to client which of my businesses already accepted (so UI can grey them out in selector)
        o["already_accepted_business_ids"] = list(accepted_offer_biz.get(o.get("id"), set()))
        visible.append(o)

    await _enrich_seller_usernames(visible, id_field="patron_id", name_field="patron_username")
    return {"offers": visible, "total": len(offers), "hidden_count": len(offers) - len(visible)}


@api_router.get("/alliances/my-offers")
async def list_my_alliance_offers(current_user: User = Depends(get_current_user)):
    """List current user's published offers (only Tier-3 owners have any)."""
    ui = await get_user_identifiers(current_user)
    user_ids = list(ui["ids"])

    has_tier3 = False
    for b in await db.businesses.find({"owner": {"$in": user_ids}}, {"_id": 0, "business_type": 1}).to_list(100):
        if BUSINESSES.get(b.get("business_type", ""), {}).get("tier", 1) == 3:
            has_tier3 = True
            break

    offers = await db.alliance_offers.find(
        {"patron_id": {"$in": user_ids}, "status": {"$in": ["open", "paused"]}},
        {"_id": 0}
    ).sort("created_at", -1).to_list(50)

    for o in offers:
        if "cancel_fee_city" not in o:
            o["cancel_fee_city"] = int(o.get("duration_days", 30)) * 100
        o.pop("penalty_city", None)
        o["acceptances_count"] = o.get("acceptances_count", 0)

    active_alliances_count = await db.contracts.count_documents({
        "patron_id": ui["primary_id"], "status": {"$in": ["active", "proposed"]}
    })

    # Per-T3-business active alliances count (for "n/25" display)
    per_business_counts: dict = {}
    async for biz in db.businesses.find(
        {"owner": {"$in": list(ui["ids"])}}, {"_id": 0, "id": 1, "business_type": 1}
    ):
        if BUSINESSES.get(biz.get("business_type", ""), {}).get("tier", 1) != 3:
            continue
        bid = biz.get("id")
        if not bid:
            continue
        per_business_counts[bid] = await db.contracts.count_documents(
            {"patron_business_id": bid, "status": {"$in": ["active", "proposed"]}}
        )

    await _enrich_seller_usernames(offers, id_field="patron_id", name_field="patron_username")
    return {
        "offers": offers,
        "has_tier3": has_tier3,
        "active_alliances": active_alliances_count,
        "max_published": 5,
        "max_alliances": 25,
        "per_business_alliances": per_business_counts,
    }


@api_router.post("/alliances/cancel-offer/{offer_id}")
async def cancel_my_alliance_offer(offer_id: str, current_user: User = Depends(get_current_user)):
    """Patron removes one of their own offers (open or paused). Existing contracts are NOT affected."""
    ui = await get_user_identifiers(current_user)
    user_ids = list(ui["ids"])
    offer = await db.alliance_offers.find_one({"id": offer_id}, {"_id": 0})
    if not offer:
        raise HTTPException(status_code=404, detail="Оффер не найден")
    if offer.get("patron_id") not in user_ids:
        raise HTTPException(status_code=403, detail="Это не ваш оффер")
    if offer.get("status") not in ("open", "paused"):
        raise HTTPException(status_code=400, detail="Оффер уже закрыт")
    await db.alliance_offers.update_one(
        {"id": offer_id},
        {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"success": True, "message": "Оффер снят с публикации."}


# ==================== COUNTER-OFFER (Встречное предложение) ====================

class CounterOfferCreate(BaseModel):
    offer_id: str
    contract_type: str       # vassal's preferred payment type
    duration_days: int = 30  # vassal's preferred duration
    comment: Optional[str] = None
    vassal_business_id: Optional[str] = None  # fix #4: vassal picks which business
    buff_id: Optional[str] = None             # fix #5: vassal may propose alternate T3 buff


@api_router.post("/alliances/counter-offer")
async def create_counter_offer(data: CounterOfferCreate, current_user: User = Depends(get_current_user)):
    """Vassal creates counter-offer for an existing patron offer"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401)
    
    vassal_id = ui["primary_id"]
    
    # Validate
    if data.contract_type not in CONTRACT_TYPES:
        raise HTTPException(status_code=400, detail="Неверный тип контракта")
    if data.duration_days < 7 or data.duration_days > 90:
        raise HTTPException(status_code=400, detail="Срок: от 7 до 90 дней")
    if data.buff_id and data.buff_id not in TIER3_BUFFS:
        raise HTTPException(status_code=400, detail="Неверный баф")
    
    # Find original offer
    offer = await db.alliance_offers.find_one({"id": data.offer_id, "status": "open"}, {"_id": 0})
    if not offer:
        raise HTTPException(status_code=404, detail="Оффер не найден")
    if offer["patron_id"] == vassal_id:
        raise HTTPException(status_code=400, detail="Нельзя отправить встречное на свой оффер")
    
    # Check limits for non-Tier3
    has_tier3 = False
    user_bizs = await db.businesses.find({"owner": {"$in": list(ui["ids"])}}, {"_id": 0, "business_type": 1, "id": 1}).to_list(100)
    for b in user_bizs:
        bc = BUSINESSES.get(b.get("business_type", ""), {})
        if bc.get("tier", 1) == 3:
            has_tier3 = True
            break
    
    if not has_tier3:
        # Count active contracts + offers
        active_contracts = await db.contracts.count_documents({
            "$or": [{"patron_id": {"$in": list(ui["ids"])}}, {"vassal_id": {"$in": list(ui["ids"])}}],
            "status": {"$in": ["active", "proposed"]}
        })
        active_counters = await db.counter_offers.count_documents({"vassal_id": vassal_id, "status": "pending"})
        if active_contracts + active_counters >= 3:
            raise HTTPException(status_code=400, detail="Лимит: 3 контракта/оффера для обычных пользователей")
    
    # Fix #4: explicit choice of vassal business; require it when multiple bizs exist
    user_bizs_full = await db.businesses.find({"owner": {"$in": list(ui["ids"])}}, {"_id": 0}).to_list(100)
    if not user_bizs_full:
        raise HTTPException(status_code=404, detail="У вас нет бизнеса")
    if data.vassal_business_id:
        vassal_biz = next((b for b in user_bizs_full if b.get("id") == data.vassal_business_id), None)
        if not vassal_biz:
            raise HTTPException(status_code=404, detail="Бизнес не найден")
    elif len(user_bizs_full) == 1:
        vassal_biz = user_bizs_full[0]
    else:
        raise HTTPException(
            status_code=400,
            detail="У вас несколько бизнесов — укажите vassal_business_id для встречного предложения.",
        )
    
    vassal_biz_cfg = BUSINESSES.get(vassal_biz.get("business_type", ""), {})
    ct_info = CONTRACT_TYPES[data.contract_type]
    user = ui["user"]

    # Fix #5: vassal may propose alternate buff; if not provided, keep patron's pick
    effective_buff_id = data.buff_id or offer.get("buff_id")
    effective_buff = TIER3_BUFFS.get(effective_buff_id, {})
    buff_is_custom = bool(data.buff_id and data.buff_id != offer.get("buff_id"))

    counter = {
        "id": str(uuid.uuid4()),
        "original_offer_id": data.offer_id,
        "patron_id": offer["patron_id"],
        "patron_username": offer.get("patron_username"),
        "patron_business_id": offer.get("patron_business_id"),
        "patron_business_name": offer.get("patron_business_name"),
        "patron_business_icon": offer.get("patron_business_icon"),
        "vassal_id": vassal_id,
        "vassal_username": user.get("username"),
        "vassal_business_id": vassal_biz["id"],
        "vassal_business_name": vassal_biz_cfg.get("name", {}).get("ru", "?"),
        "vassal_business_icon": vassal_biz_cfg.get("icon", "🏢"),
        "buff_id": effective_buff_id,
        "buff_name": effective_buff.get("name", offer.get("buff_name", "")),
        "buff_icon": effective_buff.get("icon", offer.get("buff_icon", "")),
        "buff_description": effective_buff.get("description", offer.get("buff_description", "")),
        "buff_is_custom": buff_is_custom,
        "original_buff_id": offer.get("buff_id"),
        "original_contract_type": offer.get("contract_type"),
        "proposed_contract_type": data.contract_type,
        "proposed_contract_type_name": ct_info.get("name_ru", ""),
        "proposed_contract_type_icon": ct_info.get("icon", ""),
        "proposed_vassal_pays": ct_info.get("patron_benefit", ""),
        "original_duration": offer.get("duration_days", 30),
        "proposed_duration": data.duration_days,
        # Frozen rates for the proposed contract type (fix #8)
        "tax_rate": float(ct_info.get("tax_rate", 0)),
        "material_share": float(ct_info.get("material_share", 0)),
        "daily_rent_city": float(ct_info.get("daily_rent_city", 0)),
        "comment": (data.comment or "")[:200],
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.counter_offers.insert_one(counter.copy())

    # Build rich payload so the bell shows full offer card (с принять/отклонить)
    counter_payload = {
        "kind": "counter_offer",
        "counter_offer_id": counter["id"],
        "original_offer_id": data.offer_id,
        "vassal_username": counter["vassal_username"],
        "vassal_business_name": counter["vassal_business_name"],
        "vassal_business_icon": counter["vassal_business_icon"],
        "patron_business_name": counter["patron_business_name"],
        "patron_business_icon": counter["patron_business_icon"],
        "buff_id": counter["buff_id"],
        "buff_name": counter["buff_name"],
        "buff_icon": counter["buff_icon"],
        "buff_description": counter["buff_description"],
        "buff_is_custom": counter["buff_is_custom"],
        "original_buff_id": counter["original_buff_id"],
        "original_contract_type": counter["original_contract_type"],
        "proposed_contract_type": counter["proposed_contract_type"],
        "proposed_contract_type_name": counter["proposed_contract_type_name"],
        "proposed_contract_type_icon": counter["proposed_contract_type_icon"],
        "proposed_vassal_pays": counter["proposed_vassal_pays"],
        "original_duration": counter["original_duration"],
        "proposed_duration": counter["proposed_duration"],
        "comment": counter["comment"],
    }

    # Notify patron via shared notify_user so WS push fires (bell shake) and
    # payload is delivered for rich card rendering on the frontend.
    try:
        from core.notify import notify_user as _notify_user
        patron_doc = await db.users.find_one({"id": offer["patron_id"]}, {"_id": 0})
        await _notify_user(
            db,
            patron_doc or offer["patron_id"],
            f"Встречное предложение от {user.get('username', '?')}",
            (
                f"{user.get('username', '?')} предлагает: "
                f"{ct_info.get('icon', '')} {ct_info.get('name_ru', '')} на {data.duration_days} дн. "
                f"Баф: {counter['buff_icon']} {counter['buff_name']}."
                + (f" Комментарий: {counter['comment']}" if counter["comment"] else "")
            ),
            type_key="counter_offer",
            priority="info",
            payload=counter_payload,
        )
    except Exception as _e:
        logger.warning(f"counter_offer notify failed: {_e}")

    return {"success": True, "message": "Встречное предложение отправлено!", "counter_offer_id": counter["id"]}


@api_router.get("/alliances/counter-offers")
async def get_counter_offers(current_user: User = Depends(get_current_user)):
    """Get counter-offers for current user (as patron or vassal)"""
    ui = await get_user_identifiers(current_user)
    user_ids = list(ui["ids"])
    
    as_patron = await db.counter_offers.find(
        {"patron_id": {"$in": user_ids}, "status": "pending"}, {"_id": 0}
    ).to_list(50)
    
    as_vassal = await db.counter_offers.find(
        {"vassal_id": {"$in": user_ids}}, {"_id": 0}
    ).to_list(50)
    for _grp in (as_patron, as_vassal):
        await _enrich_seller_usernames(_grp, id_field="patron_id", name_field="patron_username")
        await _enrich_seller_usernames(_grp, id_field="vassal_id", name_field="vassal_username")
    return {"as_patron": as_patron, "as_vassal": as_vassal}


@api_router.post("/alliances/counter-offer/{counter_id}/accept")
async def accept_counter_offer(counter_id: str, current_user: User = Depends(get_current_user)):
    """Patron accepts a vassal's counter-offer → creates active contract"""
    ui = await get_user_identifiers(current_user)
    counter = await db.counter_offers.find_one({"id": counter_id, "status": "pending"}, {"_id": 0})
    if not counter:
        raise HTTPException(status_code=404, detail="Встречное предложение не найдено")
    if counter["patron_id"] not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Только Патрон может принять встречное предложение")
    
    now = datetime.now(timezone.utc)
    duration = counter["proposed_duration"]
    
    contract = {
        "id": str(uuid.uuid4()),
        "type": counter["proposed_contract_type"],
        "patron_id": counter["patron_id"],
        "vassal_id": counter["vassal_id"],
        "patron_business_id": counter["patron_business_id"],
        "vassal_business_id": counter["vassal_business_id"],
        "patron_buff": counter["buff_id"],
        "status": "active",
        "duration_days": duration,
        "auto_renew": False,
        "days_elapsed": 0,
        "proposed_at": counter.get("created_at"),
        "accepted_at": now.isoformat(),
        "expires_at": (now + timedelta(days=duration)).isoformat(),
        "cancelled_at": None,
        "cancelled_by": None,
        "violation_days": [],
        "penalty_paid": False,
        "total_patron_income": 0,
        "total_vassal_savings": 0,
        "from_counter_offer": True,
        # Frozen rates carried from counter (fix #8)
        "tax_rate": float(counter.get("tax_rate", CONTRACT_TYPES.get(counter["proposed_contract_type"], {}).get("tax_rate", 0))),
        "material_share": float(counter.get("material_share", CONTRACT_TYPES.get(counter["proposed_contract_type"], {}).get("material_share", 0))),
        "daily_rent_city": float(counter.get("daily_rent_city", CONTRACT_TYPES.get(counter["proposed_contract_type"], {}).get("daily_rent_city", 0))),
    }
    await db.contracts.insert_one(contract.copy())
    
    # Set patron + buff on vassal business
    await db.businesses.update_one(
        {"id": counter["vassal_business_id"]},
        {"$set": {
            "patron_id": counter["patron_business_id"],
            "contract_id": contract["id"],
            "contract_buff": counter["buff_id"],
        }}
    )
    
    # Update counter-offer status
    await db.counter_offers.update_one({"id": counter_id}, {"$set": {"status": "accepted", "accepted_at": now.isoformat()}})

    # Notify vassal that counter-offer was accepted and alliance is active
    try:
        from core.notify import notify_user as _notify_user
        vassal_doc = await db.users.find_one({"id": counter["vassal_id"]}, {"_id": 0})
        await _notify_user(
            db,
            vassal_doc or counter["vassal_id"],
            "Встречное предложение принято",
            (
                f"@{counter.get('patron_username') or current_user.username or 'Patron'} принял ваше встречное предложение. "
                f"Альянс заключён: {counter.get('proposed_contract_type_icon','')} {counter.get('proposed_contract_type_name','')} "
                f"на {duration} дн., баф: {counter.get('buff_icon','')} {counter.get('buff_name','')}."
            ),
            type_key="counter_offer_accepted",
            priority="success",
            payload={
                "kind": "counter_offer_accepted",
                "counter_offer_id": counter_id,
                "contract_id": contract["id"],
            },
        )
    except Exception as _e:
        logger.warning(f"counter_offer accepted notify failed: {_e}")

    return {"success": True, "message": "Встречное предложение принято! Альянс заключён."}


@api_router.post("/alliances/counter-offer/{counter_id}/reject")
async def reject_counter_offer(counter_id: str, current_user: User = Depends(get_current_user)):
    """Patron rejects a counter-offer"""
    ui = await get_user_identifiers(current_user)
    counter = await db.counter_offers.find_one({"id": counter_id, "status": "pending"}, {"_id": 0})
    if not counter:
        raise HTTPException(status_code=404, detail="Не найдено")
    if counter["patron_id"] not in ui["ids"]:
        raise HTTPException(status_code=403)
    await db.counter_offers.update_one({"id": counter_id}, {"$set": {"status": "rejected", "rejected_at": datetime.now(timezone.utc).isoformat()}})

    # Notify vassal that their counter-offer was rejected
    try:
        from core.notify import notify_user as _notify_user
        vassal_doc = await db.users.find_one({"id": counter["vassal_id"]}, {"_id": 0})
        await _notify_user(
            db,
            vassal_doc or counter["vassal_id"],
            "Встречное предложение отклонено",
            (
                f"@{counter.get('patron_username') or current_user.username or 'Patron'} отклонил ваше встречное предложение "
                f"({counter.get('proposed_contract_type_icon','')} {counter.get('proposed_contract_type_name','')}, "
                f"{counter.get('proposed_duration', 30)} дн.)."
            ),
            type_key="counter_offer_rejected",
            priority="warning",
            payload={
                "kind": "counter_offer_rejected",
                "counter_offer_id": counter_id,
                "original_offer_id": counter.get("original_offer_id"),
            },
        )
    except Exception as _e:
        logger.warning(f"counter_offer rejected notify failed: {_e}")

    return {"success": True, "message": "Встречное предложение отклонено"}


@api_router.post("/alliances/counter-offer/{counter_id}/hide")
async def hide_counter_offer(counter_id: str, current_user: User = Depends(get_current_user)):
    """Hide a counter-offer (patron can hide instead of reject)"""
    ui = await get_user_identifiers(current_user)
    user_id = ui["primary_id"]
    await db.users.update_one({"id": user_id}, {"$addToSet": {"hidden_counter_offers": counter_id}})
    return {"success": True, "message": "Скрыто"}
