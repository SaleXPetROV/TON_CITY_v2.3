"""Admin: loans, collateral, seized businesses."""
from datetime import timezone, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.access import get_admin_user
from api.base import db
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


# ==================== ADMIN CREDIT MANAGEMENT ====================

@admin_router.get("/credits")
async def admin_get_credits(status: str = None, admin: User = Depends(get_admin_user)):
    """Get all credits/loans with seized building info"""
    query = {}
    if status:
        query["status"] = status
    
    credits = await db.credits.find(query, {"_id": 0}).sort("created_at", -1).to_list(200)
    
    # Enrich with seized building info
    for credit in credits:
        if credit.get("status") in ["overdue", "seized"]:
            biz_id = credit.get("collateral_business_id")
            if biz_id:
                business = await db.businesses.find_one({"id": biz_id}, {"_id": 0})
                if business:
                    credit["seized_building"] = {
                        "id": biz_id,
                        "type": business.get("type"),
                        "level": business.get("level", 1),
                        "for_sale": business.get("for_sale", False),
                        "sale_price": business.get("sale_price", 0),
                        "current_owner": business.get("owner")
                    }
    
    total_active_debt = sum(c.get("remaining", 0) for c in credits if c.get("status") in ["active", "overdue"])
    total_issued = sum(c.get("amount", 0) for c in credits)
    seized_count = sum(1 for c in credits if c.get("status") == "seized")
    
    return {
        "credits": credits,
        "total_active_debt": round(total_active_debt, 2),
        "total_issued": round(total_issued, 2),
        "active_count": sum(1 for c in credits if c.get("status") in ["active", "overdue"]),
        "seized_count": seized_count,
    }


@admin_router.get("/credits/collateral")
async def admin_get_collateral_businesses(admin: User = Depends(get_admin_user)):
    """
    List every business currently held as collateral for an active/overdue
    credit. Used by the admin "Залоговые бизнесы" panel to show:
      • which businesses are at risk
      • who owns them (the borrower)
      • how much credit is left
      • how many days remain before the business is auto-seized by the
        government (after 7 days of overdue status)
    """
    credits = await db.credits.find(
        {"status": {"$in": ["active", "overdue"]}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)

    now = datetime.now(timezone.utc)
    rows = []
    for c in credits:
        biz_id = c.get("collateral_business_id")
        if not biz_id:
            continue
        business = await db.businesses.find_one({"id": biz_id}, {"_id": 0})
        if not business:
            continue

        # Resolve borrower nickname
        borrower_id = c.get("borrower_id") or ""
        borrower_username = ""
        if borrower_id:
            b_user = await db.users.find_one(
                {"$or": [{"id": borrower_id}, {"wallet_address": borrower_id}]},
                {"_id": 0, "username": 1, "display_name": 1, "email": 1},
            )
            if b_user:
                borrower_username = b_user.get("username") or b_user.get("display_name") or b_user.get("email") or ""

        # Days until seizure (only meaningful when overdue)
        days_until_seizure = None
        overdue_since = c.get("overdue_since")
        if overdue_since:
            try:
                os_dt = datetime.fromisoformat(overdue_since.replace("Z", "+00:00"))
                if os_dt.tzinfo is None:
                    os_dt = os_dt.replace(tzinfo=timezone.utc)
                days_passed = (now - os_dt).days
                days_until_seizure = max(0, 7 - days_passed)
            except Exception:
                days_until_seizure = None

        rows.append({
            "credit_id": c.get("id"),
            "business_id": biz_id,
            "business_type": business.get("type") or business.get("business_type") or "unknown",
            "business_level": business.get("level", 1),
            "borrower_id": borrower_id,
            "borrower_username": borrower_username,
            "owner_username": business.get("owner_username") or borrower_username,
            "amount": c.get("amount", 0),
            "total_debt": c.get("total_debt", 0),
            "remaining": c.get("remaining", 0),
            "collateral_value": c.get("collateral_value", 0),
            "lender_type": c.get("lender_type"),
            "lender_name": c.get("lender_name"),
            "status": c.get("status"),
            "overdue_since": overdue_since,
            "days_until_seizure": days_until_seizure,
            "created_at": c.get("created_at"),
        })

    return {"collateral": rows, "count": len(rows)}


class SeizedPriceRequest(BaseModel):
    price: float


@admin_router.get("/credits/seized")
async def admin_get_seized_businesses(admin: User = Depends(get_admin_user)):
    """Admin «Кредиты → Изъятые»: every business repossessed by GRAM CITY
    (durability_zero or credit_default), active listing or already sold."""
    from core.seizure import list_seized
    rows = await list_seized(db)
    return {"seized": rows, "count": len(rows)}


@admin_router.post("/credits/seized/{listing_id}/price")
async def admin_set_seized_price(listing_id: str, data: SeizedPriceRequest,
                                 admin: User = Depends(get_admin_user)):
    from core.seizure import set_seized_price
    res = await set_seized_price(db, listing_id, data.price)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("reason", "error"))
    return res


@admin_router.post("/credits/seized/{listing_id}/return")
async def admin_return_seized(listing_id: str, admin: User = Depends(get_admin_user)):
    """Cancel a seized listing and return the business to its former owner."""
    from core.seizure import return_seized
    res = await return_seized(db, listing_id)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("reason", "error"))
    return res


@admin_router.get("/credit-settings")
async def admin_get_credit_settings(admin: User = Depends(get_admin_user)):
    """Get credit system settings"""
    settings = await db.game_settings.find_one({"type": "credit_settings"}, {"_id": 0})
    return settings or {"type": "credit_settings", "government_interest_rate": 0.15}


@admin_router.post("/credit-settings")
async def admin_update_credit_settings(government_interest_rate: float, admin: User = Depends(get_admin_user)):
    """Update government credit settings"""
    if government_interest_rate < 0.01 or government_interest_rate > 1.0:
        raise HTTPException(status_code=400, detail="Ставка должна быть от 1% до 100%")
    
    await db.game_settings.update_one(
        {"type": "credit_settings"},
        {"$set": {
            "type": "credit_settings",
            "government_interest_rate": government_interest_rate,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
        upsert=True
    )
    
    return {"status": "updated", "government_interest_rate": government_interest_rate}
