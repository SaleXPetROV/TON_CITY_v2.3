"""Promo codes: admin tools and activation by a player."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from core import promo_codes
from core.promo_codes import PromoCreateRequest, PromoFundingRequest
from api.access import get_admin_user, get_current_user, require_scope
from api.base import db
from api.catalog import get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


@admin_router.post("/promo/create")
async def admin_create_promo(data: PromoCreateRequest, admin: User = Depends(require_scope("finance"))):
    return await promo_codes.create(db, admin.id, data)


@admin_router.get("/promos")
async def admin_get_promos(admin: User = Depends(get_admin_user)):
    return await promo_codes.list_open(db)


@admin_router.post("/promo/{promo_id}/fund")
async def admin_fund_promo(promo_id: str, data: PromoFundingRequest, admin: User = Depends(require_scope("finance"))):
    return await promo_codes.fund(db, admin.id, promo_id, data.confirmed_micro)


@admin_router.delete("/promo/{promo_id}")
async def admin_delete_promo(promo_id: str, admin: User = Depends(require_scope("finance"))):
    return await promo_codes.close(db, admin.id, promo_id)


# ==================== PROMO CODE ACTIVATION ====================

class PromoActivateRequest(BaseModel):
    code: str

@api_router.post("/promo/activate")
async def activate_promo_code(
    data: Optional[PromoActivateRequest] = None,
    code: Optional[str] = None,
    current_user: User = Depends(get_current_user)
):
    """Activate a promo code and add balance. Accepts code in body or query parameter."""
    # Support both body and query parameter
    promo_code = code
    if data and data.code:
        promo_code = data.code
    if not promo_code:
        raise HTTPException(status_code=400, detail="Код промокода обязателен")
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    
    return await promo_codes.activate(db, ui["user"].get("id"), promo_code)
