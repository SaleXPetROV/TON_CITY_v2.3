"""Trade contracts and direct trades between players."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

import market_maker
from core.helpers import owner_key, nz_or
from api.access import get_current_user
from api.base import db
from api.catalog import BUSINESS_TYPES, _insufficient_funds, _tat_live, get_user_identifiers, translate_resource_name
from api.models import Contract, CreateContractRequest, TradeResourceRequest, User

api_router = APIRouter(prefix="/api")


# ==================== TRADE ROUTES ====================

@api_router.post("/trade/contract")
async def create_contract(request: CreateContractRequest, current_user: User = Depends(get_current_user)):
    """Create a resource supply contract"""
    seller_biz = await db.businesses.find_one({"id": request.seller_business_id}, {"_id": 0})
    buyer_biz = await db.businesses.find_one({"id": request.buyer_business_id}, {"_id": 0})
    
    if not seller_biz or seller_biz["owner"] != current_user.wallet_address:
        raise HTTPException(status_code=404, detail="Seller business not found")
    
    if not buyer_biz:
        raise HTTPException(status_code=404, detail="Buyer business not found")
    
    seller_bt = BUSINESS_TYPES.get(seller_biz["business_type"], {})
    buyer_bt = BUSINESS_TYPES.get(buyer_biz["business_type"], {})
    
    if seller_bt.get("produces") != request.resource_type:
        raise HTTPException(status_code=400, detail="Seller doesn't produce this resource")
    
    if buyer_bt.get("requires") != request.resource_type:
        raise HTTPException(status_code=400, detail="Buyer doesn't need this resource")
    
    contract = Contract(
        seller_id=current_user.wallet_address,
        buyer_id=buyer_biz["owner"],
        seller_business_id=request.seller_business_id,
        buyer_business_id=request.buyer_business_id,
        resource_type=request.resource_type,
        amount_per_hour=request.amount_per_hour,
        price_per_unit=request.price_per_unit,
        expires_at=(datetime.now(timezone.utc) + timedelta(days=request.duration_days)).isoformat()
    )
    contract_dict = contract.model_dump()
    contract_dict['created_at'] = contract_dict['created_at'].isoformat()
    await db.contracts.insert_one(contract_dict.copy())
    
    return {"contract_id": contract.id, "status": "pending_acceptance"}

@api_router.post("/trade/contract/accept/{contract_id}")
async def accept_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Accept a supply contract"""
    contract = await db.contracts.find_one({"id": contract_id}, {"_id": 0})
    
    if not contract or contract["buyer_id"] != current_user.wallet_address:
        raise HTTPException(status_code=404, detail="Contract not found")
    
    await db.contracts.update_one(
        {"id": contract_id},
        {"$set": {"is_active": True}}
    )
    
    return {"status": "accepted", "contract_id": contract_id}


# ==================== COOPERATION CONTRACTS ====================

class CoopContractCreate(BaseModel):
    resource_type: str
    amount_per_day: float
    price_per_unit: float  # $CITY per 1 unit, every tier (tier 1 was per 10 before; such docs lack price_basis)
    duration_days: int = 30

@api_router.post("/cooperation/create")
async def create_coop_contract(data: CoopContractCreate, current_user: User = Depends(get_current_user)):
    """Create a public cooperation contract offering daily resource supply"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    user = ui["user"]
    
    if data.amount_per_day <= 0 or data.price_per_unit <= 0 or data.duration_days <= 0:
        raise HTTPException(status_code=400, detail="Некорректные параметры контракта")
    if data.duration_days > 90:
        raise HTTPException(status_code=400, detail="Максимальная длительность 90 дней")
    
    # Determine resource tier
    tier1_resources = ["energy", "scrap", "quartz", "cu", "traffic", "cooling", "biomass"]
    tier3_resources = ["neuro_core", "gold_bill", "license_token", "luck_chip", "war_protocol", "bio_module", "gateway_code"]
    
    resource_tier = 1 if data.resource_type in tier1_resources else (3 if data.resource_type in tier3_resources else 2)
    
    # Tier 1 is traded per unit, but no less than the minimum lot a day
    if resource_tier == 1 and int(data.amount_per_day) < market_maker.TIER1_MIN_LOT:
        raise HTTPException(status_code=400, detail=f"Для товаров первого эшелона — от {market_maker.TIER1_MIN_LOT} шт. в день")
    
    # Check user has this resource for first delivery (contract executes immediately)
    user_id = user.get("id", "")
    user_amount = user.get("resources", {}).get(data.resource_type, 0)
    if user_amount < data.amount_per_day:
        res_name = translate_resource_name(data.resource_type)
        raise HTTPException(status_code=400, detail=f"Недостаточно {res_name} для первой поставки. Доступно: {int(user_amount)}")
    
    contract = {
        "id": str(uuid.uuid4()),
        "seller_id": user_id,
        "seller_username": user.get("username"),
        "seller_avatar": user.get("avatar"),
        "resource_type": data.resource_type,
        "resource_tier": resource_tier,
        "amount_per_day": data.amount_per_day,
        "price_per_unit": data.price_per_unit,
        "price_basis": "unit",
        "duration_days": data.duration_days,
        "days_remaining": data.duration_days,
        "buyer_id": None,
        "buyer_username": None,
        "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "started_at": None,
        "expires_at": None,
    }
    
    await db.coop_contracts.insert_one(contract.copy())
    return {"status": "created", "contract_id": contract["id"]}


@api_router.get("/cooperation/list")
async def list_coop_contracts(current_user: User = Depends(get_current_user)):
    """Get all open cooperation contracts, filtering hidden ones"""
    ui = await get_user_identifiers(current_user)
    user_doc = ui.get("user") or {}
    hidden_contracts = set(user_doc.get("hidden_contracts", []))
    
    contracts = await db.coop_contracts.find(
        {"status": {"$in": ["open", "active"]}},
        {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    
    # Enrich active contracts with progress info
    now = datetime.now(timezone.utc)
    for c in contracts:
        if c.get("status") == "active" and c.get("started_at"):
            try:
                started = datetime.fromisoformat(str(c["started_at"]).replace('Z', '+00:00'))
                days_elapsed = (now - started).days
                duration = c.get("duration_days", 30)
                c["days_elapsed"] = days_elapsed
                c["days_remaining"] = max(0, duration - days_elapsed)
            except (ValueError, TypeError):
                pass
    
    visible = [c for c in contracts if c.get("id") not in hidden_contracts]
    
    return {"contracts": visible, "total": len(contracts), "hidden_count": len(contracts) - len(visible)}


@api_router.post("/cooperation/accept/{contract_id}")
async def accept_coop_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Accept a cooperation contract as buyer"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    user = ui["user"]
    
    contract = await db.coop_contracts.find_one({"id": contract_id, "status": "open"}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден или уже принят")
    
    if contract["seller_id"] == user.get("id"):
        raise HTTPException(status_code=400, detail="Нельзя принять свой контракт")
    
    # Calculate first day cost
    if contract.get("price_per_10") is not None:            # resource_supply docs: price per 10 units
        daily_cost = (contract["amount_per_day"] / 10) * contract["price_per_10"]
    elif contract.get("price_basis") == "unit" or int(contract.get("resource_tier") or 1) != 1:
        daily_cost = contract["amount_per_day"] * float(contract.get("price_per_unit") or 0)
    else:                                                   # old tier-1 coop docs: price was per 10 units
        daily_cost = contract["amount_per_day"] * float(contract.get("price_per_unit") or 0) / 10
    daily_cost_ton = daily_cost / 1000  # Convert $CITY to TON
    
    from core.balance import total_available_ton as _tat
    if (await _tat_live(user)) + 1e-9 < daily_cost_ton:
        raise await _insufficient_funds(user, daily_cost_ton)
    
    now = datetime.now(timezone.utc)
    await db.coop_contracts.update_one(
        {"id": contract_id},
        {"$set": {
            "buyer_id": user.get("id"),
            "buyer_username": user.get("username"),
            "status": "active",
            "started_at": now.isoformat(),
            "expires_at": (now + timedelta(days=contract["duration_days"])).isoformat(),
        }}
    )
    
    return {"status": "accepted", "contract_id": contract_id}


@api_router.post("/cooperation/cancel/{contract_id}")
async def cancel_coop_contract(contract_id: str, current_user: User = Depends(get_current_user)):
    """Cancel own open contract"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    
    contract = await db.coop_contracts.find_one({"id": contract_id}, {"_id": 0})
    if not contract:
        raise HTTPException(status_code=404, detail="Контракт не найден")
    
    if contract["seller_id"] != ui["user"].get("id"):
        raise HTTPException(status_code=403, detail="Это не ваш контракт")
    
    if contract["status"] not in ["open"]:
        raise HTTPException(status_code=400, detail="Можно отменить только открытый контракт")
    
    await db.coop_contracts.update_one(
        {"id": contract_id},
        {"$set": {"status": "cancelled"}}
    )
    
    return {"status": "cancelled"}


@api_router.post("/trade/spot")
async def spot_trade(request: TradeResourceRequest, current_user: User = Depends(get_current_user)):
    """DISABLED. The old direct business-to-business trade let the owner of EITHER
    side start a deal, so a seller could pick someone else's business as the buyer
    and debit that player's balance without consent; it moved money but no
    resources, and matched owners by wallet only (players with e-mail accounts
    could not use it at all). The app trades through the market (listings);
    the old page that called this endpoint is no longer routed."""
    raise HTTPException(status_code=410, detail="Прямая сделка между бизнесами отключена — используйте рынок")


@api_router.get("/trade/contracts")
async def get_user_contracts(current_user: User = Depends(get_current_user)):
    """Get user's contracts"""
    contracts = await db.contracts.find({
        "$or": nz_or([
            {"seller_id": owner_key(current_user)},
            {"buyer_id": current_user.wallet_address},
            {"seller_id": current_user.id},
            {"buyer_id": current_user.id},
        ])
    }, {"_id": 0}).to_list(100)
    
    return {"contracts": contracts}
