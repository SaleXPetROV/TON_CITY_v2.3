"""Alliance contracts between patrons and players."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from business_config import BUSINESSES
from api.access import get_current_user
from api.base import db, logger, resolve_business_config
from api.catalog import RESOURCE_NAMES, get_user_identifiers, translate_resource_name
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== CONTRACT SYSTEM V2: ALLIANCES ====================

class ContractProposal(BaseModel):
    type: str          # "tax_haven" | "raw_material" | "tech_umbrella"
    vassal_business_id: str
    patron_buff: str   # buff key from TIER3_BUFFS
    duration_days: int = 30  # V2: contract duration
    auto_renew: bool = False  # V2: auto-renewal option


CONTRACT_TYPES = {
    "tax_haven": {
        "name_ru": "Налоговая Гавань",
        "name_en": "Tax Haven",
        "description_ru": "Вассал платит 10% с каждой продажи ресурсов на маркетплейсе.",
        "vassal_benefit": "Выбранный Патроном баф",
        "patron_benefit": "10% от выручки вассала при продаже",
        "icon": "🏝️",
        "color": "#f59e0b",
        "penalty_city": 500,
        # Frozen on offer/contract (fix #8): vassal pays this share of each TON sale
        "tax_rate": 0.10,
    },
    "raw_material": {
        "name_ru": "Сырьевой Придаток",
        "name_en": "Raw Material",
        "description_ru": "Вассал отдаёт 15% произведённых товаров Патрону.",
        "vassal_benefit": "Выбранный Патроном баф",
        "patron_benefit": "15% ресурсов вассала",
        "icon": "⚙️",
        "color": "#3b82f6",
        "penalty_city": 750,
        "material_share": 0.15,
    },
    "tech_umbrella": {
        "name_ru": "Технологический Зонтик",
        "name_en": "Tech Umbrella",
        "description_ru": "Вассал тратит на 30% меньше ремонтных комплектов.",
        "vassal_benefit": "-30% стоимость ремонта + баф Патрона",
        "patron_benefit": "Фиксированная рента 100 $CITY/день",
        "icon": "🛡️",
        "color": "#22c55e",
        "penalty_city": 300,
        "daily_rent_city": 100,
    },
    "resource_supply": {
        "name_ru": "Поставка ресурсов",
        "name_en": "Resource Supply",
        "description_ru": "Продавец обязуется поставлять ресурсы покупателю ежедневно по фиксированной цене.",
        "vassal_benefit": "Гарантированные поставки ресурсов по сниженной цене",
        "patron_benefit": "Стабильный покупатель и гарантированный доход",
        "icon": "📦",
        "color": "#8b5cf6",
        "penalty_city": 200,
    },
}


class ResourceContractCreate(BaseModel):
    """Contract that any user can create - resource supply"""
    resource_type: str
    amount_per_day: float
    price_per_10: float  # Price per 10 units
    duration_days: int = 30
    business_id: str  # Seller's business that produces the resource


@api_router.post("/contracts/create-supply")
async def create_supply_contract(data: ResourceContractCreate, current_user: User = Depends(get_current_user)):
    """Any user can create a resource supply contract (open for anyone to accept)"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    user = ui["user"]
    
    if data.amount_per_day <= 0 or data.price_per_10 <= 0:
        raise HTTPException(status_code=400, detail="Некорректные параметры контракта")
    if data.duration_days < 7 or data.duration_days > 90:
        raise HTTPException(status_code=400, detail="Длительность: от 7 до 90 дней")
    
    # Verify business ownership
    business = await db.businesses.find_one({"id": data.business_id}, {"_id": 0})
    if not business or business.get("owner") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Бизнес не найден или не ваш")
    if business.get("is_zero_business") or business.get("level") == 0:
        # A free lease can't hand its whole output to another account at any price it likes:
        # its goods leave only through the market, at the level-0 system price.
        raise HTTPException(status_code=403, detail="Бесплатный бизнес не может заключать контракты поставки")
    
    biz_cfg = resolve_business_config(business.get("business_type", ""))
    produces = biz_cfg.get("produces", "")
    if produces != data.resource_type:
        raise HTTPException(status_code=400, detail=f"Этот бизнес производит {translate_resource_name(produces)}, а не {translate_resource_name(data.resource_type)}")
    
    user_id = user.get("id", "")
    daily_income = data.amount_per_day * data.price_per_10 / 10
    
    contract = {
        "id": str(uuid.uuid4()),
        "type": "resource_supply",
        "seller_id": user_id,
        "seller_username": user.get("username"),
        "seller_business_id": data.business_id,
        "seller_business_type": business.get("business_type"),
        "resource_type": data.resource_type,
        "resource_name": translate_resource_name(data.resource_type),
        "amount_per_day": data.amount_per_day,
        "price_per_10": data.price_per_10,
        "daily_income_city": round(daily_income, 2),
        "duration_days": data.duration_days,
        "buyer_id": None,
        "buyer_username": None,
        "buyer_business_id": None,
        "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "accepted_at": None,
        "expires_at": None,
        "sale_tax": True,      # every delivery pays the sale tax of the resource's tier (core.production_supply)
    }
    
    await db.supply_contracts.insert_one(contract.copy())
    return {"success": True, "contract_id": contract["id"], "message": f"Контракт создан: {int(data.amount_per_day)} {translate_resource_name(data.resource_type)}/день"}


@api_router.get("/contracts/supply-market")
async def get_supply_market(current_user: User = Depends(get_current_user)):
    """Get all open supply contracts (marketplace for resource contracts)"""
    contracts = await db.supply_contracts.find(
        {"status": "open"},
        {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    
    # Enrich with business info
    for c in contracts:
        biz = await db.businesses.find_one({"id": c.get("seller_business_id")}, {"_id": 0, "business_type": 1})
        biz_cfg = BUSINESSES.get((biz or {}).get("business_type", ""), {})
        c["seller_business_name"] = biz_cfg.get("name", {}).get("ru", "?")
        c["seller_business_icon"] = biz_cfg.get("icon", "📦")
        c["resource_icon"] = RESOURCE_NAMES.get(c.get("resource_type", ""), c.get("resource_type", ""))
    
    return {"contracts": contracts}


@api_router.post("/contracts/supply/{contract_id}/accept")
async def accept_supply_contract(contract_id: str, buyer_business_id: str = None, current_user: User = Depends(get_current_user)):
    """Accept a resource supply contract as buyer"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    user = ui["user"]
    
    contract = await db.supply_contracts.find_one({"id": contract_id, "status": "open"}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден или уже принят")
    
    user_id = user.get("id", "")
    if contract["seller_id"] == user_id:
        raise HTTPException(status_code=400, detail="Нельзя принять свой контракт")
    
    now = datetime.now(timezone.utc)
    duration = contract.get("duration_days", 30)
    
    await db.supply_contracts.update_one(
        {"id": contract_id},
        {"$set": {
            "buyer_id": user_id,
            "buyer_username": user.get("username"),
            "buyer_business_id": buyer_business_id,
            "status": "active",
            "accepted_at": now.isoformat(),
            "expires_at": (now + timedelta(days=duration)).isoformat(),
        }}
    )
    
    # Notification for seller
    notif = {
        "id": str(uuid.uuid4()),
        "user_id": contract["seller_id"],
        "type": "supply_contract_accepted",
        "title": f"📦 Контракт принят: {contract.get('resource_name', '')}",
        "message": (
            f"{user.get('username', '?')} принял ваш контракт на поставку.\n"
            f"Ресурс: {contract.get('resource_name', '')} — {int(contract.get('amount_per_day', 0))} ед./день\n"
            f"Цена: {contract.get('price_per_10', 0)} $CITY за 10 ед.\n"
            f"Ваш доход: ~{contract.get('daily_income_city', 0)} $CITY/день\n"
            f"Срок: {duration} дней"
        ),
        "contract_id": contract_id,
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
    
    return {"success": True, "message": f"Контракт принят! Поставки начнутся автоматически."}


@api_router.post("/contracts/supply/{contract_id}/cancel")
async def cancel_supply_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Cancel own supply contract"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401)
    
    contract = await db.supply_contracts.find_one({"id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден")
    
    user_id = ui["user"].get("id", "")
    is_seller = contract["seller_id"] == user_id
    is_buyer = contract.get("buyer_id") == user_id
    
    if not is_seller and not is_buyer:
        raise HTTPException(status_code=403, detail="Это не ваш контракт")
    
    if contract["status"] == "open" and is_seller:
        await db.supply_contracts.update_one({"id": contract_id}, {"$set": {"status": "cancelled"}})
        return {"success": True, "message": "Контракт отменён"}
    
    if contract["status"] == "active":
        await db.supply_contracts.update_one(
            {"id": contract_id},
            {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat()}}
        )
        return {"success": True, "message": "Контракт расторгнут"}
    
    raise HTTPException(status_code=400, detail="Контракт нельзя отменить в текущем статусе")


@api_router.get("/contracts/types")
async def get_contract_types():
    """Get available contract types"""
    return {"types": [{"id": k, **v} for k, v in CONTRACT_TYPES.items()]}
