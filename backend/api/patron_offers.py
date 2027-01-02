"""Patrons' offers to players: create, accept, end."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from core.dtutils import to_aware
from business_config import BUSINESSES, TIER3_BUFFS
from core import atomic
from api.access import get_current_user
from api.alliances import CONTRACT_TYPES, ContractProposal
from api.base import db, logger, send_alliance_notification
from api.catalog import debit_user_split, get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")


# === PATRON OFFER SYSTEM (Alliance Offers) ===

class PatronOfferCreate(BaseModel):
    buff_id: str          # from TIER3_BUFFS
    contract_type: str    # "tax_haven" | "raw_material" | "tech_umbrella"
    duration_days: int = 30


@api_router.post("/alliances/publish-offer")
async def publish_patron_offer(data: PatronOfferCreate, current_user: User = Depends(get_current_user)):
    """Patron publishes a public offer for vassals to browse and accept"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401)
    
    if data.buff_id not in TIER3_BUFFS:
        raise HTTPException(status_code=400, detail="Неверный баф")
    if data.contract_type not in CONTRACT_TYPES:
        raise HTTPException(status_code=400, detail="Неверный тип контракта")
    if data.duration_days < 7 or data.duration_days > 90:
        raise HTTPException(status_code=400, detail="Длительность: от 7 до 90 дней")
    
    # Find patron's Tier 3 business
    patron_biz = None
    all_bizs = await db.businesses.find({"owner": {"$in": list(ui["ids"])}}, {"_id": 0}).to_list(100)
    for b in all_bizs:
        bc = BUSINESSES.get(b.get("business_type", ""), {})
        if bc.get("tier", 1) == 3:
            patron_biz = b
            break
    if not patron_biz:
        raise HTTPException(status_code=403, detail="Нужен бизнес Эшелона 3")
    
    # V4: Limit 5 published offers + reject if patron's specific T3 business already at 25 active contracts
    active_offers_count = await db.alliance_offers.count_documents(
        {"patron_business_id": patron_biz["id"], "status": "open"}
    )
    if active_offers_count >= 5:
        raise HTTPException(status_code=400, detail="Лимит: 5 опубликованных офферов. Отмените старые, чтобы создать новые.")
    active_alliances_as_patron = await db.contracts.count_documents({
        "patron_business_id": patron_biz["id"], "status": {"$in": ["active", "proposed"]}
    })
    if active_alliances_as_patron >= 25:
        raise HTTPException(status_code=400, detail="У этого T3-бизнеса уже 25 активных альянсов — расторгните или дождитесь окончания одного, чтобы публиковать новые офферы.")
    
    patron_biz_cfg = BUSINESSES.get(patron_biz.get("business_type", ""), {})
    buff_info = TIER3_BUFFS[data.buff_id]
    ct_info = CONTRACT_TYPES[data.contract_type]
    user = ui["user"]
    
    offer = {
        "id": str(uuid.uuid4()),
        "patron_id": ui["primary_id"],
        "patron_username": user.get("username"),
        "patron_business_id": patron_biz["id"],
        "patron_business_type": patron_biz.get("business_type"),
        "patron_business_name": patron_biz_cfg.get("name", {}).get("ru", "?"),
        "patron_business_icon": patron_biz_cfg.get("icon", "🏢"),
        "patron_level": patron_biz.get("level", 1),
        "buff_id": data.buff_id,
        "buff_name": buff_info.get("name", ""),
        "buff_icon": buff_info.get("icon", ""),
        "buff_description": buff_info.get("description", ""),
        "contract_type": data.contract_type,
        "contract_type_name": ct_info.get("name_ru", ""),
        "contract_type_icon": ct_info.get("icon", ""),
        "vassal_pays": ct_info.get("patron_benefit", ""),
        "cancel_fee_city": data.duration_days * 100,
        "duration_days": data.duration_days,
        # Frozen-at-publish rates (fix #8): used by execution engine, immune to config drift
        "tax_rate": float(ct_info.get("tax_rate", 0)),
        "material_share": float(ct_info.get("material_share", 0)),
        "daily_rent_city": float(ct_info.get("daily_rent_city", 0)),
        "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    
    await db.alliance_offers.insert_one(offer.copy())
    return {"success": True, "offer_id": offer["id"], "message": "Оффер опубликован!"}


@api_router.post("/alliances/accept/{offer_id}")
async def accept_alliance_offer(offer_id: str, vassal_business_id: str = None, current_user: User = Depends(get_current_user)):
    """Vassal accepts a patron's public offer → creates active contract + sets patron"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401)
    
    offer = await db.alliance_offers.find_one({"id": offer_id, "status": "open"}, {"_id": 0})
    if not offer:
        raise HTTPException(status_code=404, detail="Оффер не найден или уже принят")
    
    vassal_id = ui["primary_id"]
    if offer["patron_id"] == vassal_id:
        raise HTTPException(status_code=400, detail="Нельзя принять свой оффер")
    
    # Find vassal's business
    user_businesses = await db.businesses.find({"owner": {"$in": list(ui["ids"])}}, {"_id": 0}).to_list(50)
    if not user_businesses:
        raise HTTPException(status_code=404, detail="У вас нет бизнеса")

    if vassal_business_id:
        vassal_biz = next((b for b in user_businesses if b.get("id") == vassal_business_id), None)
        if not vassal_biz:
            raise HTTPException(status_code=404, detail="Бизнес не найден")
    elif len(user_businesses) == 1:
        vassal_biz = user_businesses[0]
    else:
        raise HTTPException(
            status_code=400,
            detail="У вас несколько бизнесов — выберите, какой будет работать по этому офферу.",
        )
    
    # V3: Prevent self-contract (own businesses)
    patron_owner = None
    patron_biz_doc = await db.businesses.find_one({"id": offer.get("patron_business_id")}, {"_id": 0, "owner": 1})
    if patron_biz_doc:
        patron_owner = patron_biz_doc.get("owner")
    if patron_owner and patron_owner in ui["ids"]:
        raise HTTPException(status_code=400, detail="Нельзя заключить контракт со своим бизнесом")
    
    # V5: Per-vassal-business limit:
    #   • Non-T3 business: max 1 active alliance contract.
    #   • T3 business as vassal: no limit (it has its own role as patron with 25-cap).
    vassal_biz_cfg_check = BUSINESSES.get(vassal_biz.get("business_type", ""), {})
    if vassal_biz_cfg_check.get("tier", 1) != 3:
        _active_count = await db.contracts.count_documents({
            "vassal_business_id": vassal_biz["id"],
            "status": {"$in": ["active", "proposed"]},
        })
        if _active_count >= 1:
            raise HTTPException(
                status_code=400,
                detail="Лимит: один бизнес (не Эшелон 3) может состоять только в одном альянсе одновременно."
            )
    
    # V4: Patron must have <25 active alliances (as patron of this specific T3 business). Beyond that, offers are paused.
    patron_active_alliances = await db.contracts.count_documents({
        "patron_business_id": offer["patron_business_id"], "status": {"$in": ["active", "proposed"]}
    })
    if patron_active_alliances >= 25:
        raise HTTPException(status_code=400, detail="У этого T3-бизнеса уже 25 активных альянсов — оффер временно недоступен.")

    # V4: Check duplicate — same patron + vassal pair already in active contract
    dup = await db.contracts.find_one({
        "patron_id": offer["patron_id"],
        "vassal_id": vassal_id,
        "vassal_business_id": vassal_biz["id"],
        "status": {"$in": ["active", "proposed"]},
    })
    if dup:
        raise HTTPException(status_code=400, detail="Вы уже состоите в активном альянсе с этим патроном по этому бизнесу.")

    vassal_biz_cfg = BUSINESSES.get(vassal_biz.get("business_type", ""), {})
    now = datetime.now(timezone.utc)
    duration = offer.get("duration_days", 30)

    # V4: Decide if vassal becomes a "real vassal" (patron_id linkage) or just gets the buff.
    # Vassal joins under patron only if BOTH conditions hold:
    #  (a) vassal's business has no current patron_id, AND
    #  (b) patron has fewer than 25 vassals (count of businesses with patron_id == patron's t3 business)
    patron_business_id = offer["patron_business_id"]
    current_patron_id = vassal_biz.get("patron_id")
    patron_vassals_count = await db.businesses.count_documents({"patron_id": patron_business_id})
    will_set_patron = (not current_patron_id) and (patron_vassals_count < 25)

    # Create active contract
    contract = {
        "id": str(uuid.uuid4()),
        "type": offer["contract_type"],
        "patron_id": offer["patron_id"],
        "vassal_id": vassal_id,
        "patron_business_id": offer["patron_business_id"],
        "vassal_business_id": vassal_biz["id"],
        "patron_buff": offer["buff_id"],
        "status": "active",
        "duration_days": duration,
        "auto_renew": False,
        "days_elapsed": 0,
        "proposed_at": offer.get("created_at"),
        "accepted_at": now.isoformat(),
        "expires_at": (now + timedelta(days=duration)).isoformat(),
        "cancelled_at": None,
        "cancelled_by": None,
        "violation_days": [],
        "penalty_paid": False,
        "total_patron_income": 0,
        "total_vassal_savings": 0,
        "patron_linkage": will_set_patron,  # marker so we know to clear patron_id on cancel
        "from_offer_id": offer_id,
        # Frozen rates copied from offer (fix #8) so config drift can't change live contracts
        "tax_rate": float(offer.get("tax_rate", CONTRACT_TYPES.get(offer["contract_type"], {}).get("tax_rate", 0))),
        "material_share": float(offer.get("material_share", CONTRACT_TYPES.get(offer["contract_type"], {}).get("material_share", 0))),
        "daily_rent_city": float(offer.get("daily_rent_city", CONTRACT_TYPES.get(offer["contract_type"], {}).get("daily_rent_city", 0))),
    }
    await db.contracts.insert_one(contract.copy())

    # Apply buff (always) and patron_id (only if will_set_patron). Stamp last_patron_change
    # so the 7-day cooldown protects the freshly-set patron until then.
    biz_update = {
        "contract_id": contract["id"],
        "contract_buff": offer["buff_id"],
    }
    if will_set_patron:
        biz_update["patron_id"] = patron_business_id
        biz_update["last_patron_change"] = now.isoformat()
    await db.businesses.update_one({"id": vassal_biz["id"]}, {"$set": biz_update})

    # V4: Track acceptances on offer but DO NOT close it — offer stays "open" so other vassals can also accept.
    await db.alliance_offers.update_one(
        {"id": offer_id},
        {
            "$inc": {"acceptances_count": 1},
            "$push": {"acceptances": {"vassal_id": vassal_id, "vassal_business_id": vassal_biz["id"], "accepted_at": now.isoformat()}},
        },
    )

    # V4: If patron-business now hit 25 active alliances, auto-pause its open offers
    new_alliance_count = patron_active_alliances + 1
    if new_alliance_count >= 25:
        await db.alliance_offers.update_many(
            {"patron_business_id": offer["patron_business_id"], "status": "open"},
            {"$set": {"status": "paused", "paused_reason": "limit_25_alliances", "paused_at": now.isoformat()}},
        )
        # Fix #10: notify patron about auto-pause
        try:
            await send_alliance_notification(
                db, offer["patron_id"], "offers_paused_limit", {},
                extra_fields={"patron_business_id": offer["patron_business_id"]},
            )
        except Exception as _e:
            logger.warning(f"offers_paused_limit notif failed: {_e}")
    
    # Notification for patron
    ct_info = CONTRACT_TYPES.get(offer["contract_type"], {})
    notif = {
        "id": str(uuid.uuid4()),
        "user_id": offer["patron_id"],
        "type": "alliance_accepted",
        "title": f"Альянс принят: {ct_info.get('icon', '')} {ct_info.get('name_ru', '')}",
        "message": (
            f"{ui['user'].get('username', '?')} вступил в альянс.\n"
            f"Бизнес: {vassal_biz_cfg.get('icon', '')} {vassal_biz_cfg.get('name', {}).get('ru', '')}\n"
            f"Вы получаете: {ct_info.get('patron_benefit', '')}\n"
            f"Срок: {duration} дней"
        ),
        "contract_id": contract["id"],
        "read": False,
        "created_at": now.isoformat(),
    }
    try:
        from core.notify import notify_user as _nu_generic
        await _nu_generic(db, notif.get("user_id"), title=notif.get("title", ""), message=notif.get("message", ""),
                          type_key=notif.get("type", "system"), priority=notif.get("priority", "info"),
                          payload={k: v for k, v in notif.items() if k not in ("id", "user_id", "title", "message", "type", "priority", "read", "created_at")})
    except Exception as _e:
        logger.warning(f"notify failed: {_e}")
    
    return {"success": True, "message": f"Альянс заключён! Покровительство и баф активированы."}


@api_router.get("/contracts/my")
async def get_patron_contracts(current_user: User = Depends(get_current_user)):
    """Get all contracts for current user (as patron and vassal)"""
    ui = await get_user_identifiers(current_user)
    user_ids = list(ui["ids"])
    hidden = set((ui.get("user") or {}).get("hidden_contracts", []))

    contracts_as_patron = await db.contracts.find(
        {"patron_id": {"$in": user_ids}}, {"_id": 0}
    ).to_list(100)

    contracts_as_vassal = await db.contracts.find(
        {"vassal_id": {"$in": user_ids}}, {"_id": 0}
    ).to_list(100)
    
    # Filter hidden
    contracts_as_patron = [c for c in contracts_as_patron if c.get("id") not in hidden]
    contracts_as_vassal = [c for c in contracts_as_vassal if c.get("id") not in hidden]

    async def enrich(contracts):
        result = []
        now = datetime.now(timezone.utc)
        for c in contracts:
            pbiz = await db.businesses.find_one({"id": c.get("patron_business_id")}, {"_id": 0, "business_type": 1})
            vbiz = await db.businesses.find_one({"id": c.get("vassal_business_id")}, {"_id": 0, "business_type": 1})
            pu = await db.users.find_one({"$or": [{"id": c.get("patron_id")}, {"wallet_address": c.get("patron_id")}]}, {"_id": 0, "username": 1})
            vu = await db.users.find_one({"$or": [{"id": c.get("vassal_id")}, {"wallet_address": c.get("vassal_id")}]}, {"_id": 0, "username": 1})
            pbiz_cfg = BUSINESSES.get((pbiz or {}).get("business_type", ""), {})
            vbiz_cfg = BUSINESSES.get((vbiz or {}).get("business_type", ""), {})
            
            # V2: Calculate progress
            duration = c.get("duration_days", 30)
            accepted_at = c.get("accepted_at")
            expires_at = c.get("expires_at")
            days_elapsed = 0
            days_remaining = duration
            progress_pct = 0
            
            if accepted_at and c.get("status") == "active":
                accepted_dt = to_aware(accepted_at)
                days_elapsed = (now - accepted_dt).days if accepted_dt else 0
                days_remaining = max(0, duration - days_elapsed)
                progress_pct = min(100, round((days_elapsed / duration) * 100, 1))
            
            contract_type = CONTRACT_TYPES.get(c.get("type", ""), {})
            
            result.append({
                **c,
                "patron_username": (pu or {}).get("username", "?"),
                "vassal_username": (vu or {}).get("username", "?"),
                "patron_business_name": pbiz_cfg.get("name", {}).get("ru", "?"),
                "patron_business_icon": pbiz_cfg.get("icon", "🏢"),
                "patron_business_level": (pbiz or {}).get("level", 1),
                "vassal_business_name": vbiz_cfg.get("name", {}).get("ru", "?"),
                "vassal_business_icon": vbiz_cfg.get("icon", "🏢"),
                "vassal_business_level": (vbiz or {}).get("level", 1),
                "buff_data": TIER3_BUFFS.get(c.get("patron_buff", ""), {}),
                "contract_type_data": contract_type,
                # V2 fields
                "days_elapsed": days_elapsed,
                "days_remaining": days_remaining,
                "progress_pct": progress_pct,
                "patron_benefit_text": contract_type.get("patron_benefit", ""),
                "vassal_benefit_text": contract_type.get("vassal_benefit", ""),
                "cancel_fee_city": int(duration) * 100,
            })
        return result

    return {
        "as_patron": await enrich(contracts_as_patron),
        "as_vassal": await enrich(contracts_as_vassal),
    }


@api_router.get("/contracts/history")
async def get_contracts_history(current_user: User = Depends(get_current_user)):
    """V2: Get completed/cancelled contract history"""
    ui = await get_user_identifiers(current_user)
    user_ids = list(ui["ids"])

    history = await db.contracts.find(
        {
            "$or": [
                {"patron_id": {"$in": user_ids}},
                {"vassal_id": {"$in": user_ids}},
            ],
            "status": {"$in": ["cancelled", "completed", "expired", "rejected"]},
        },
        {"_id": 0}
    ).sort("cancelled_at", -1).to_list(50)

    result = []
    for c in history:
        contract_type = CONTRACT_TYPES.get(c.get("type", ""), {})
        pu = await db.users.find_one({"$or": [{"id": c.get("patron_id")}, {"wallet_address": c.get("patron_id")}]}, {"_id": 0, "username": 1})
        vu = await db.users.find_one({"$or": [{"id": c.get("vassal_id")}, {"wallet_address": c.get("vassal_id")}]}, {"_id": 0, "username": 1})
        
        is_patron = c.get("patron_id") in ui["ids"]
        role = "patron" if is_patron else "vassal"
        
        result.append({
            **c,
            "role": role,
            "patron_username": (pu or {}).get("username", "?"),
            "vassal_username": (vu or {}).get("username", "?"),
            "contract_type_data": contract_type,
            "buff_data": TIER3_BUFFS.get(c.get("patron_buff", ""), {}),
        })

    return {"history": result}


@api_router.post("/contracts/propose")
async def propose_contract(data: ContractProposal, current_user: User = Depends(get_current_user)):
    """Patron proposes a contract to a vassal"""
    ui = await get_user_identifiers(current_user)
    patron_id = ui["primary_id"]

    valid_types = list(CONTRACT_TYPES.keys())
    if data.type not in valid_types:
        raise HTTPException(status_code=400, detail="Неверный тип контракта")
    if data.patron_buff not in TIER3_BUFFS:
        raise HTTPException(status_code=400, detail="Неверный ID бафа")

    # Find patron's Tier 3 business
    patron_biz = None
    all_bizs = await db.businesses.find({"owner": {"$in": list(ui["ids"])}}, {"_id": 0}).to_list(100)
    for b in all_bizs:
        bc = BUSINESSES.get(b.get("business_type", ""), {})
        if bc.get("tier", 1) == 3:
            patron_biz = b
            break
    if not patron_biz:
        raise HTTPException(status_code=403, detail="Нужен бизнес Эшелона 3 для заключения контрактов")

    # Find vassal's business
    vassal_biz = await db.businesses.find_one({"id": data.vassal_business_id}, {"_id": 0})
    if not vassal_biz:
        raise HTTPException(status_code=404, detail="Бизнес вассала не найден")

    vassal_id = vassal_biz["owner"]
    if vassal_id in ui["ids"]:
        raise HTTPException(status_code=400, detail="Нельзя заключить контракт с самим собой")

    # Check for existing active/proposed contract
    existing = await db.contracts.find_one({
        "patron_business_id": patron_biz["id"],
        "vassal_business_id": data.vassal_business_id,
        "status": {"$in": ["proposed", "active"]},
    })
    if existing:
        raise HTTPException(status_code=400, detail="Контракт уже существует или ожидает принятия")

    # V2: Validate duration
    if data.duration_days < 7 or data.duration_days > 90:
        raise HTTPException(status_code=400, detail="Длительность контракта: от 7 до 90 дней")

    contract = {
        "id": str(uuid.uuid4()),
        "type": data.type,
        "patron_id": patron_id,
        "vassal_id": vassal_id,
        "patron_business_id": patron_biz["id"],
        "vassal_business_id": data.vassal_business_id,
        "patron_buff": data.patron_buff,
        "status": "proposed",
        "duration_days": data.duration_days,
        "auto_renew": data.auto_renew,
        "days_elapsed": 0,
        "proposed_at": datetime.now(timezone.utc).isoformat(),
        "accepted_at": None,
        "expires_at": None,
        "cancelled_at": None,
        "cancelled_by": None,
        "violation_days": [],
        "penalty_paid": False,
        "total_patron_income": 0,
        "total_vassal_savings": 0,
        "patron_rating_change": 0,
        "vassal_rating_change": 0,
    }
    await db.contracts.insert_one(contract)
    del contract["_id"]
    
    # V2: Create notification for vassal
    patron_user = ui["user"]
    patron_biz_cfg = BUSINESSES.get(patron_biz.get("business_type", ""), {})
    vassal_biz_cfg = BUSINESSES.get(vassal_biz.get("business_type", ""), {})
    contract_type_info = CONTRACT_TYPES.get(data.type, {})
    buff_info = TIER3_BUFFS.get(data.patron_buff, {})
    
    notif = {
        "id": str(uuid.uuid4()),
        "user_id": vassal_id,
        "type": "contract_proposal",
        "title": f"Новый контракт: {contract_type_info.get('icon', '')} {contract_type_info.get('name_ru', data.type)}",
        "message": (
            f"{patron_user.get('username', '?')} ({patron_biz_cfg.get('icon', '')} {patron_biz_cfg.get('name', {}).get('ru', '')}) "
            f"предлагает контракт на {data.duration_days} дн.\n"
            f"Ваш бизнес: {vassal_biz_cfg.get('icon', '')} {vassal_biz_cfg.get('name', {}).get('ru', '')}\n"
            f"Вы получаете баф: {buff_info.get('icon', '')} {buff_info.get('name', '')} — {buff_info.get('description', '')}\n"
            f"Вы отдаёте: {contract_type_info.get('patron_benefit', '')}\n"
            f"Штраф за досрочное расторжение: {data.duration_days * 100} $CITY (срок × 100)"
        ),
        "contract_id": contract["id"],
        "read": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        from core.notify import notify_user as _nu_generic
        await _nu_generic(db, notif.get("user_id"), title=notif.get("title", ""), message=notif.get("message", ""),
                          type_key=notif.get("type", "system"), priority=notif.get("priority", "info"),
                          payload={k: v for k, v in notif.items() if k not in ("id", "user_id", "title", "message", "type", "priority", "read", "created_at")})
    except Exception as _e:
        logger.warning(f"notify failed: {_e}")
    
    return {"success": True, "contract_id": contract["id"], "message": "Предложение контракта отправлено"}


@api_router.post("/contracts/{contract_id}/accept")
async def patron_accept_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Vassal accepts a contract proposal"""
    ui = await get_user_identifiers(current_user)
    contract = await db.contracts.find_one({"id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден")
    if contract.get("vassal_id") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Это не ваш контракт")
    if contract.get("status") != "proposed":
        raise HTTPException(status_code=400, detail="Контракт уже не в статусе предложения")

    # V2: Set expiry based on duration
    duration = contract.get("duration_days", 30)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=duration)).isoformat()
    
    # V2: Set contract buff AND patron_id on vassal's business (patronage through contract)
    # Only set patron_id if the vassal's business has no patron yet (respect 7-day rule).
    vassal_biz_pre = await db.businesses.find_one(
        {"id": contract["vassal_business_id"]}, {"_id": 0, "patron_id": 1, "last_patron_change": 1}
    ) or {}
    biz_set = {
        "contract_buff": contract["patron_buff"],
        "contract_id": contract["id"],
    }
    if not vassal_biz_pre.get("patron_id"):
        biz_set["patron_id"] = contract["patron_business_id"]
        biz_set["last_patron_change"] = now.isoformat()
    await db.businesses.update_one(
        {"id": contract["vassal_business_id"]},
        {"$set": biz_set}
    )
    await db.contracts.update_one(
        {"id": contract_id},
        {"$set": {
            "status": "active",
            "accepted_at": now.isoformat(),
            "expires_at": expires_at,
        }}
    )
    
    # V2: Notification for patron that contract was accepted
    vassal_user = await db.users.find_one(
        {"$or": [{"id": contract["vassal_id"]}, {"wallet_address": contract["vassal_id"]}]},
        {"_id": 0, "username": 1}
    )
    vassal_biz = await db.businesses.find_one({"id": contract["vassal_business_id"]}, {"_id": 0})
    vassal_biz_cfg = BUSINESSES.get((vassal_biz or {}).get("business_type", ""), {})
    contract_type_info = CONTRACT_TYPES.get(contract.get("type", ""), {})
    
    notif = {
        "id": str(uuid.uuid4()),
        "user_id": contract["patron_id"],
        "type": "contract_accepted",
        "title": f"Контракт принят: {contract_type_info.get('icon', '')} {contract_type_info.get('name_ru', '')}",
        "message": (
            f"{(vassal_user or {}).get('username', '?')} принял ваш контракт «{contract_type_info.get('name_ru', '')}».\n"
            f"Бизнес вассала: {vassal_biz_cfg.get('icon', '')} {vassal_biz_cfg.get('name', {}).get('ru', '')}\n"
            f"Вы получаете: {contract_type_info.get('patron_benefit', '')}\n"
            f"Срок: {duration} дней"
        ),
        "contract_id": contract["id"],
        "read": False,
        "created_at": now.isoformat(),
    }
    try:
        from core.notify import notify_user as _nu_generic
        await _nu_generic(db, notif.get("user_id"), title=notif.get("title", ""), message=notif.get("message", ""),
                          type_key=notif.get("type", "system"), priority=notif.get("priority", "info"),
                          payload={k: v for k, v in notif.items() if k not in ("id", "user_id", "title", "message", "type", "priority", "read", "created_at")})
    except Exception as _e:
        logger.warning(f"notify failed: {_e}")
    
    return {"success": True, "message": "Контракт принят! Покровительство и баф активированы."}


@api_router.post("/contracts/{contract_id}/reject")
async def patron_reject_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Vassal rejects a contract proposal"""
    ui = await get_user_identifiers(current_user)
    contract = await db.contracts.find_one({"id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден")
    if contract.get("vassal_id") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Это не ваш контракт")
    if contract.get("status") != "proposed":
        raise HTTPException(status_code=400, detail="Нельзя отклонить уже принятый контракт")

    await db.contracts.update_one(
        {"id": contract_id},
        {"$set": {"status": "rejected", "cancelled_at": datetime.utcnow().replace(tzinfo=timezone.utc).isoformat(), "cancelled_by": "vassal"}}
    )
    return {"success": True, "message": "Контракт отклонён"}


@api_router.post("/contracts/{contract_id}/cancel")
async def patron_cancel_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    return await atomic.run(db, lambda store: _cancel_patron(store, contract_id, current_user))


async def _cancel_patron(db, contract_id, current_user):
    ui = await get_user_identifiers(current_user)
    contract = await db.contracts.find_one({"id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден")

    is_patron = contract.get("patron_id") in ui["ids"]
    is_vassal = contract.get("vassal_id") in ui["ids"]
    if not is_patron and not is_vassal:
        raise HTTPException(status_code=403, detail="У вас нет доступа к этому контракту")
    if contract.get("status") not in ["proposed", "active"]:
        raise HTTPException(status_code=400, detail="Контракт уже не активен")

    now = datetime.now(timezone.utc)
    duration_days = int(contract.get("duration_days", 30))
    # Fixed fee schedule: 100 $CITY per day of contract duration
    penalty_amount = duration_days * 100

    # V6: Grace period — if the contract has been paused/inactive for ≥3 days
    # (e.g. patron is on sale, terms-violation pause), the side that wants to
    # break the alliance pays no penalty.
    inactive_since_raw = contract.get("inactive_since")
    if inactive_since_raw:
        try:
            inactive_since = datetime.fromisoformat(str(inactive_since_raw).replace('Z', '+00:00'))
            if (now - inactive_since).days >= 3:
                penalty_amount = 0
        except (ValueError, TypeError):
            pass

    # Apply fee only for active (already accepted) contracts. Proposals can be withdrawn for free.
    if contract.get("status") == "active" and penalty_amount > 0:
        canceller_user_id_or_wallet = contract["patron_id"] if is_patron else contract["vassal_id"]
        counterparty_user_id_or_wallet = contract["vassal_id"] if is_patron else contract["patron_id"]

        canceller = await db.users.find_one(
            {"$or": [{"id": canceller_user_id_or_wallet}, {"wallet_address": canceller_user_id_or_wallet}]},
            {"_id": 0, "balance_ton": 1}
        )
        canceller_balance_city = (canceller or {}).get("balance_ton", 0) * 1000
        if canceller_balance_city < penalty_amount:
            raise HTTPException(
                status_code=400,
                detail=f"Недостаточно $CITY для расторжения. Нужно {penalty_amount} $CITY (срок {duration_days} дн. × 100)."
            )
        paid = await debit_user_split({"$or": [{"id": canceller_user_id_or_wallet},
                                      {"wallet_address": canceller_user_id_or_wallet}]},
                                      penalty_amount / 1000, use_bonus=False)
        if not paid["ok"]:
            raise HTTPException(409, "insufficient_available_balance")
        credited = await db.users.update_one(
            {"$or": [{"id": counterparty_user_id_or_wallet}, {"wallet_address": counterparty_user_id_or_wallet}]},
            {"$inc": {"balance_ton": paid["from_real"]}})
        if not credited.matched_count:
            raise HTTPException(409, "counterparty_missing")

    # Detach buff/contract from vassal's business — patron_id stays (patron change has 7-day cooldown rule)
    biz_unset = {"contract_buff": "", "contract_id": ""}
    await db.businesses.update_one(
        {"id": contract.get("vassal_business_id")},
        {"$unset": biz_unset}
    )
    cancelled_by = "patron" if is_patron else "vassal"

    rating_change = -1 if penalty_amount > 0 else 0

    await db.contracts.update_one(
        {"id": contract_id},
        {"$set": {
            "status": "cancelled",
            "cancelled_at": now.isoformat(),
            "cancelled_by": cancelled_by,
            "penalty_paid": penalty_amount > 0 and contract.get("status") == "active",
            "penalty_amount": penalty_amount if contract.get("status") == "active" else 0,
        }}
    )

    # V4: Unpause patron's offers if they fall below 25 active alliances
    patron_id_for_offers = contract.get("patron_id")
    if patron_id_for_offers:
        remaining = await db.contracts.count_documents({
            "patron_id": patron_id_for_offers, "status": {"$in": ["active", "proposed"]}
        })
        if remaining < 25:
            await db.alliance_offers.update_many(
                {"patron_id": patron_id_for_offers, "status": "paused", "paused_reason": "limit_25_alliances"},
                {"$set": {"status": "open"}, "$unset": {"paused_reason": "", "paused_at": ""}},
            )

    # Notifications for BOTH sides
    contract_type_info = CONTRACT_TYPES.get(contract.get("type", ""), {})
    canceller_name = (ui["user"] or {}).get("username", "?")
    canceller_role_ru = "Патрон" if is_patron else "Вассал"
    title = f"Контракт расторгнут: {contract_type_info.get('icon', '')} {contract_type_info.get('name_ru', '')}"

    # Counterparty notification
    if contract.get("status") == "proposed":
        counterparty_msg = f"{canceller_role_ru} {canceller_name} отозвал предложение контракта."
        canceller_msg = "Вы отозвали предложение контракта без штрафа."
    else:
        counterparty_msg = (
            f"{canceller_role_ru} {canceller_name} расторгнул контракт.\n"
            f"Срок был: {duration_days} дн.\n"
            f"Вы получили компенсацию: {penalty_amount} $CITY"
        )
        canceller_msg = (
            f"Вы расторгли контракт ({duration_days} дн.).\n"
            f"С вашего баланса списано {penalty_amount} $CITY (штраф = срок × 100)."
        )

    counterparty_id = contract["vassal_id"] if is_patron else contract["patron_id"]
    canceller_id = contract["patron_id"] if is_patron else contract["vassal_id"]

    notif_counterparty = {
        "id": str(uuid.uuid4()),
        "user_id": counterparty_id,
        "type": "contract_cancelled",
        "title": title,
        "message": counterparty_msg,
        "contract_id": contract_id,
        "read": False,
        "created_at": now.isoformat(),
    }
    notif_canceller = {
        "id": str(uuid.uuid4()),
        "user_id": canceller_id,
        "type": "contract_cancelled_self",
        "title": title,
        "message": canceller_msg,
        "contract_id": contract_id,
        "read": False,
        "created_at": now.isoformat(),
    }
    await db.notifications.insert_many([notif_counterparty, notif_canceller])

    msg = (
        f"Контракт расторгнут. Штраф {penalty_amount} $CITY списан."
        if penalty_amount > 0 and contract.get("status") == "active"
        else "Контракт расторгнут без штрафа."
    )
    return {"success": True, "message": msg, "penalty": penalty_amount if contract.get("status") == "active" else 0}


@api_router.get("/contracts/{contract_id}")
async def get_patron_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Get contract details"""
    ui = await get_user_identifiers(current_user)
    contract = await db.contracts.find_one({"id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден")
    if contract.get("patron_id") not in ui["ids"] and contract.get("vassal_id") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Нет доступа")
    buff_data = TIER3_BUFFS.get(contract.get("patron_buff", ""), {})
    type_data = CONTRACT_TYPES.get(contract.get("type", ""), {})
    return {**contract, "buff_data": buff_data, "contract_type_data": type_data}
