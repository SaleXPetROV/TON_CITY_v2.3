"""Deliveries under contracts and the payback of a business."""
from typing import Optional, Any, Dict, List

from fastapi import APIRouter, Body, HTTPException, Depends
from pydantic import BaseModel

from api.access import get_admin_user, get_current_user
from api.base import db
from api.catalog import get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


# Include routers
# ═══════════════════════ Доставка по контрактам (deliveries.py) ═══════════════════════
def _delivery_err(e):
    return HTTPException(status_code=400, detail={"code": e.code, **(e.extra or {})})


@api_router.get("/deliveries/my")
async def deliveries_my(current_user: User = Depends(get_current_user)):
    import deliveries as _dl
    return await _dl.my_shipments(db, {"id": current_user.id})


@api_router.get("/deliveries/map")
async def deliveries_map(current_user: User = Depends(get_current_user)):
    import deliveries as _dl
    return await _dl.map_data(db, {"id": current_user.id})


@api_router.post("/deliveries/{shipment_id}/speedup")
async def deliveries_speedup(shipment_id: str, current_user: User = Depends(get_current_user)):
    import deliveries as _dl
    try:
        return await _dl.speedup(db, {"id": current_user.id}, shipment_id)
    except _dl.DeliveryError as e:
        raise _delivery_err(e)


class DeliveryContractBusinesses(BaseModel):
    business_ids: List[str] = []


@api_router.put("/deliveries/contracts/{contract_id}/businesses")
async def deliveries_bind_contract(contract_id: str, body: DeliveryContractBusinesses,
                                   current_user: User = Depends(get_current_user)):
    """ТЗ L5: the buyer names the businesses a delivery contract feeds (empty — automatic order)."""
    import deliveries as _dl
    try:
        return await _dl.bind_contract(db, current_user.id, contract_id, body.business_ids)
    except _dl.DeliveryError as e:
        raise _delivery_err(e)


# ───────────── Окупаемость при идеальных условиях (backend/payback.py) ─────────────
@api_router.get("/payback/business/{business_id}")
async def payback_of_my_business(business_id: str, current_user: User = Depends(get_current_user)):
    """My business: payback of what it cost at its level, and of its next upgrade — in ideal conditions."""
    import payback as _pb
    account = (await get_user_identifiers(current_user))["user"] or {}
    owners = [account[k] for k in ("id", "wallet_address", "email") if account.get(k)]
    biz = await db.businesses.find_one({"id": business_id, "owner": {"$in": owners}}, {"_id": 0})
    if not biz:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    return await _pb.for_business(db, biz)


@api_router.get("/payback/type/{business_type}")
async def payback_of_a_type(business_type: str, level: int = 1, price_ton: Optional[float] = None):
    """A business on the map / for sale: payback of `price_ton` at `level`, in ideal conditions (public numbers)."""
    import payback as _pb
    from business_config import BUSINESSES as _B, BUSINESS_KEY_MAP as _K
    if business_type not in _B and _K.get(business_type) not in _B:
        raise HTTPException(status_code=404, detail="Нет такого бизнеса")
    if price_ton is not None and not (0 <= float(price_ton) < 1e9):
        raise HTTPException(status_code=400, detail="Неверная цена")
    return await _pb.for_type(db, business_type, max(1, min(10, int(level or 1))), price_ton)


@api_router.get("/deliveries/availability/{business_type}")
async def deliveries_availability(business_type: str, level: int = 1, lang: str = "en"):
    import deliveries as _dl
    return {"inputs": await _dl.availability(db, business_type, level, lang if lang in _dl.LANGS else "en")}


@admin_router.get("/deliveries")
async def admin_deliveries(admin: User = Depends(get_admin_user)):
    import deliveries as _dl
    return await _dl.admin_state(db)


@admin_router.put("/deliveries/settings")
async def admin_deliveries_settings(body: Dict[str, Any] = Body(...), admin: User = Depends(get_admin_user)):
    import deliveries as _dl
    try:
        return await _dl.save_settings(db, body or {})
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Неверное значение")
