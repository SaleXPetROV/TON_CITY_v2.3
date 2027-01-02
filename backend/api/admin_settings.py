"""Admin: system switches, fees, business production settings."""
from fastapi import APIRouter, Body, HTTPException, Depends
from pydantic import BaseModel

from core import recipe_versions
from api.access import get_admin_user
from api.base import db, logger
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


# ==================== ADMIN ROUTES ====================

# System settings (stored in DB)
async def get_system_settings():
    """Get current system settings from DB"""
    settings = await db.system_settings.find_one({"type": "fees"}, {"_id": 0})
    if not settings:
        # Default settings
        settings = {
            "type": "fees",
            "income_tax": 0.10,  # 10% подоходный налог
            "withdrawal_fee": 0.03,  # 3% комиссия вывода
            "resale_commission": 0.15,  # 15% при перепродаже
            "trade_commission": 0.0,  # 0% торговая комиссия (отменена)
            "min_withdrawal": 1.0
        }
        await db.system_settings.insert_one(settings)
        # Strip Mongo-injected _id so the response stays JSON-serialisable.
        settings.pop("_id", None)
    return settings

class FeeSettingsUpdate(BaseModel):
    income_tax: float = None
    withdrawal_fee: float = None
    resale_commission: float = None
    trade_commission: float = None
    min_withdrawal: float = None

@admin_router.get("/settings/email-2fa")
async def admin_get_email_2fa_setting(admin: User = Depends(get_admin_user)):
    """Read the global email-2FA enforcement flag.

    When `force_all=True`, /api/auth/login will require an email verification code
    for EVERY user regardless of their per-account `is_email_2fa_enabled` flag.
    """
    doc = await db.admin_settings.find_one({"type": "auth_settings"}, {"_id": 0})
    return {"force_all": bool((doc or {}).get("email_2fa_force_all", False))}


class Email2FAToggle(BaseModel):
    force_all: bool


@admin_router.post("/settings/email-2fa")
async def admin_set_email_2fa_setting(
    data: Email2FAToggle, admin: User = Depends(get_admin_user)
):
    """Flip the global email-2FA enforcement flag without code redeploy."""
    await db.admin_settings.update_one(
        {"type": "auth_settings"},
        {"$set": {"email_2fa_force_all": bool(data.force_all)}},
        upsert=True,
    )
    logger.info(
        "Admin %s set email_2fa_force_all = %s",
        admin.username or admin.email,
        data.force_all,
    )
    return {"status": "updated", "force_all": bool(data.force_all)}


@admin_router.get("/settings/telegram-registration")
async def admin_get_tg_registration_setting(admin: User = Depends(get_admin_user)):
    """Read the global Telegram Mini App registration-choice flag.

    When `choice_enabled=True` (default) an unlinked Telegram identity opening
    the Mini App is shown the create/link choice modal. When False the Mini App
    silently registers a fresh account (as if the user tapped "Create new")."""
    doc = await db.admin_settings.find_one({"type": "telegram_registration"}, {"_id": 0})
    enabled = False if not doc or doc.get("choice_enabled") is None else bool(doc.get("choice_enabled"))
    return {"choice_enabled": enabled}


class TgRegistrationToggle(BaseModel):
    choice_enabled: bool


@admin_router.post("/settings/telegram-registration")
async def admin_set_tg_registration_setting(
    data: TgRegistrationToggle, admin: User = Depends(get_admin_user)
):
    """Flip the global Telegram Mini App registration-choice modal on/off."""
    await db.admin_settings.update_one(
        {"type": "telegram_registration"},
        {"$set": {"choice_enabled": bool(data.choice_enabled)}},
        upsert=True,
    )
    logger.info(
        "Admin %s set telegram_registration.choice_enabled = %s",
        admin.username or admin.email, data.choice_enabled,
    )
    return {"status": "updated", "choice_enabled": bool(data.choice_enabled)}
async def admin_get_fee_settings(admin: User = Depends(get_admin_user)):
    """Получить настройки комиссий"""
    settings = await get_system_settings()
    return settings

@admin_router.post("/settings/fees")
async def admin_update_fee_settings(data: FeeSettingsUpdate, admin: User = Depends(get_admin_user)):
    """Обновить настройки комиссий"""
    update_data = {}
    
    if data.income_tax is not None:
        if data.income_tax < 0 or data.income_tax > 0.5:
            raise HTTPException(status_code=400, detail="Налог должен быть от 0% до 50%")
        update_data["income_tax"] = data.income_tax
        
    if data.withdrawal_fee is not None:
        if data.withdrawal_fee < 0 or data.withdrawal_fee > 0.2:
            raise HTTPException(status_code=400, detail="Комиссия вывода должна быть от 0% до 20%")
        update_data["withdrawal_fee"] = data.withdrawal_fee
        
    if data.resale_commission is not None:
        if data.resale_commission < 0 or data.resale_commission > 0.5:
            raise HTTPException(status_code=400, detail="Комиссия перепродажи должна быть от 0% до 50%")
        update_data["resale_commission"] = data.resale_commission
        
    if data.trade_commission is not None:
        if data.trade_commission < 0 or data.trade_commission > 0.2:
            raise HTTPException(status_code=400, detail="Торговая комиссия должна быть от 0% до 20%")
        update_data["trade_commission"] = data.trade_commission
        
    if data.min_withdrawal is not None:
        if data.min_withdrawal < 0.1 or data.min_withdrawal > 100:
            raise HTTPException(status_code=400, detail="Минимальный вывод от 0.1 до 100 GRAM")
        update_data["min_withdrawal"] = data.min_withdrawal
    
    if update_data:
        await db.system_settings.update_one(
            {"type": "fees"},
            {"$set": update_data},
            upsert=True
        )
        logger.info(f"Admin {admin.username} updated fee settings: {update_data}")
    
    settings = await get_system_settings()
    return {"status": "updated", "settings": settings}


# ==================== ADMIN: BUSINESS PRODUCTION / CONSUMPTION EDITOR ====================
# View & edit how much each business TYPE produces / consumes per level (1..10).


@admin_router.get("/business-config")
async def admin_get_business_config(admin: User = Depends(get_admin_user)):
    from business_config import get_business_config_matrix
    version = await recipe_versions.sync(db, bootstrap=True)
    return {"businesses":get_business_config_matrix(), "version":version}


@admin_router.put("/business-config/{business_type}")
async def admin_update_business_config(business_type: str, payload: dict = Body(...),
                                       admin: User = Depends(get_admin_user)):
    from business_config import get_business_config_entry
    version = await recipe_versions.publish(db, admin.id, payload.get("version"), business_type, payload)
    return {"success":True, "business":get_business_config_entry(business_type), "version":version}


@admin_router.post("/business-config/rollback/{version}")
async def rollback_business_config(version: int, payload: dict = Body(...), admin: User = Depends(get_admin_user)):
    current = await recipe_versions.publish(db,admin.id,payload.get("version"),restore=version)
    return {"success":True, "version":current}
