"""Loans: limits, issuing, repayment, the settings of a player's bank."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from core.money import number
from business_config import BUSINESSES
from game_systems import BankingSystem
from core.helpers import is_owner
from core.credit_repayment import estimate_credit_deduction
from core import loan_funding, atomic
from api.access import get_current_user
from api.base import db, logger
from api.catalog import debit_user_split, get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== CREDIT / LENDING SYSTEM ====================

class BankReserveRequest(BaseModel):
    request_id: str
    amount: float
    release: bool = False


@api_router.post("/credit/bank/{bank_id}/reserve")
async def credit_bank_reserve(bank_id: str, data: BankReserveRequest, current_user: User = Depends(get_current_user)):
    return await atomic.once(db, "bank_reserve", current_user.id, data.request_id, [bank_id, data.model_dump()],
        lambda store, op: loan_funding.reserve_bank(store, current_user.id, bank_id, data.amount, data.release, op))


class CreditSystemRequest(BaseModel):
    request_id: str
    collateral_business_id: str
    amount: float
    salary_deduction_percent: float
    lender_type: str = "government"  # "government" or bank_business_id

@api_router.get("/credit/calculate/{business_id}")
async def calculate_max_credit(business_id: str, current_user: User = Depends(get_current_user)):
    """Calculate max credit for a business as collateral"""
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    
    ui = await get_user_identifiers(current_user)
    if not ui["user"] or not is_owner(business, ui["ids"]):
        raise HTTPException(status_code=403, detail="Это не ваш бизнес")
    import zero_business as _zb
    if int(business.get("level", 1) or 0) == 0 or await _zb.has_zero_business(db, ui["ids"]):
        raise HTTPException(status_code=403, detail="Кредит доступен только для бизнеса 1 уровня и выше.")
    
    # Check if already in collateral
    existing = await db.credits.find_one({
        "collateral_business_id": business_id,
        "status": {"$in": ["active", "overdue"]}
    })
    if existing:
        raise HTTPException(status_code=400, detail="Этот бизнес уже в залоге")
    
    biz_type = business.get("business_type", "")
    level = business.get("level", 1)
    plot_value = 0
    total_value, max_credit = await loan_funding.valuation(db, business, current_user.id)

    # Get government and bank rates
    gov_settings = await db.game_settings.find_one({"type": "credit_settings"}, {"_id": 0})
    gov_rate = gov_settings.get("government_interest_rate", 0.15) if gov_settings else 0.15
    
    # Get available banks for lending
    banks = await db.businesses.find(
        {"business_type": {"$in": ["gram_bank"]}, "durability": {"$gte": 50}},
        {"_id": 0}
    ).to_list(20)
    
    bank_options = []
    for bank in banks:
        bank_owner = bank.get("owner", "")
        if bank_owner in ui["ids"]:
            continue  # Can't borrow from own bank
        bank_settings = await db.credit_bank_settings.find_one({"bank_id": bank["id"]}, {"_id": 0})
        interest = bank_settings.get("interest_rate", 0.20) if bank_settings else 0.20
        overdue_days = bank_settings.get("overdue_penalty_days", 3) if bank_settings else 3
        try:
            owner = await loan_funding.bank_owner(db, bank)
        except HTTPException:
            continue
        if owner["id"] == current_user.id:
            continue
        bank_options.append({
            "available": await loan_funding.available(db, loan_funding.bank_pool(bank["id"], owner["id"])),
            "bank_id": bank["id"],
            "bank_name": bank.get("name") or "Банк",
            "owner": bank_owner,
            "level": bank.get("level", 1),
            "interest_rate": min(interest, 0.40),
            "overdue_penalty_days": overdue_days,
            "max_salary_deduction": 0.40,
        })
    
    return {
        "business_id": business_id,
        "business_type": biz_type,
        "business_level": level,
        "business_value": round(total_value, 2),
        "plot_value": plot_value,
        "max_credit": max_credit,
        "minimum_payment_pct": (gov_settings or {}).get("minimum_payment_pct", 1),
        "government": {
            "available": await loan_funding.available(db, loan_funding.GOV),
            "interest_rate": gov_rate,
            "max_salary_deduction": 0.40,
        },
        "banks": bank_options,
    }


@api_router.post("/credit/apply")
async def apply_for_credit(data: CreditSystemRequest, current_user: User = Depends(get_current_user)):
    return await atomic.once(db, "loan_issue", current_user.id, data.request_id, data.model_dump(),
        lambda store, op: _issue_loan(store, data, current_user, op))


async def _issue_loan(db, data, current_user, op):
    from core import wallet
    from core.money import debit
    import math
    import ledger
    loan_funding.units(data.amount)
    if not math.isfinite(data.salary_deduction_percent):
        raise HTTPException(422, "invalid_deduction")
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    user = ui["user"]
    
    # Check existing active loans
    active_loans = await db.credits.count_documents({
        "$or": [{"borrower_id": uid} for uid in ui["ids"]],
        "status": {"$in": ["active", "overdue"]}
    })
    if active_loans >= 3:
        raise HTTPException(status_code=400, detail="Максимум 3 активных кредита")
    
    # Verify collateral business
    business = await db.businesses.find_one({"id": data.collateral_business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    if not is_owner(business, ui["ids"]):
        raise HTTPException(status_code=403, detail="Это не ваш бизнес")
    import zero_business as _zb
    if int(business.get("level", 1) or 0) == 0 or await _zb.has_zero_business(db, ui["ids"]):
        raise HTTPException(status_code=403, detail="Кредит доступен только для бизнеса 1 уровня и выше. Прокачайте бизнес нулевого уровня.")
    
    existing_collateral = await db.credits.find_one({
        "collateral_business_id": data.collateral_business_id,
        "status": {"$in": ["active", "overdue"]}
    })
    if existing_collateral:
        raise HTTPException(status_code=400, detail="Этот бизнес уже в залоге")
    
    # Cannot take credit if business is currently on sale
    if business.get("on_sale") or business.get("status") == "on_sale":
        raise HTTPException(status_code=400, detail="Бизнес на продаже — снимите с продажи, чтобы оформить кредит")
    
    # Calculate business value and max credit (same logic as calculate_max_credit)
    if business.get("is_seized") or business.get("rental_id") or business.get("is_trial"):
        raise HTTPException(409, "collateral_unavailable")
    biz_type = business.get("business_type", "")
    total_value, max_credit = await loan_funding.valuation(db, business, user["id"])
    if data.amount > max_credit:
        raise HTTPException(409, detail=f"Подтверждённый лимит залога — {max_credit:g} GRAM")
    settings = await db.game_settings.find_one({"type": "credit_settings"}) or {}
    fund = loan_funding.GOV
    is_bank = data.lender_type != "government"
    
    if is_bank:
        bank = await db.businesses.find_one({"id": data.lender_type}, {"_id": 0})
        if not bank or bank.get("business_type") != "gram_bank" or bank.get("durability", 0) < 50 or bank.get("is_seized") or bank.get("on_sale"):
            raise HTTPException(status_code=400, detail="Указанный банк не найден")
        
        bank_settings = await db.credit_bank_settings.find_one({"bank_id": data.lender_type}, {"_id": 0})
        interest_rate = min(bank_settings.get("interest_rate", 0.20) if bank_settings else 0.20, 0.40)
        overdue_days = bank_settings.get("overdue_penalty_days", 3) if bank_settings else 3
        max_deduction = 0.40  # Changed from 0.25 to 0.40 (40%)
        owner = await loan_funding.bank_owner(db, bank)
        from core.referral_qualification import relationship
        if await relationship(db, user, owner):
            raise HTTPException(409, "related_bank")
        lender_id = owner["id"]
        fund = loan_funding.bank_pool(bank["id"], lender_id)
        lender_name = f"Банк (Ур. {bank.get('level', 1)})"
    else:
        gov_settings = await db.game_settings.find_one({"type": "credit_settings"}, {"_id": 0})
        interest_rate = gov_settings.get("government_interest_rate", 0.15) if gov_settings else 0.15
        overdue_days = 7
        max_deduction = 0.40  # 40%
        lender_id = "government"
        lender_name = "Государство"
    
    if data.salary_deduction_percent < 1 or data.salary_deduction_percent > max_deduction * 100:
        raise HTTPException(status_code=400, detail=f"Процент с зарплаты должен быть от 1% до {int(max_deduction*100)}%")
    
    if not 0 <= interest_rate <= 0.40 or not isinstance(overdue_days,int) or overdue_days < 1:
        raise HTTPException(409, "invalid_credit_terms")
    total_debt = float(debit(number(data.amount) * (1 + number(interest_rate))))
    
    credit = {
        "id": str(uuid.uuid4()),
        "borrower_id": user.get("id", ""),
        "borrower_wallet": user.get("wallet_address", ""),
        "lender_type": "bank" if is_bank else "government",
        "lender_id": lender_id,
        "lender_bank_id": data.lender_type if is_bank else None,
        "lender_name": lender_name,
        "collateral_business_id": data.collateral_business_id,
        "collateral_business_type": biz_type,
        "collateral_value": round(total_value, 2),
        "amount": data.amount,
        "funding_account": fund, "contract_version": 2, "principal_paid": 0,
        "minimum_payment": loan_funding.minimum(data.amount, settings),
        "interest_rate": interest_rate,
        "total_debt": total_debt,
        "paid": 0.0,
        "remaining": total_debt,
        "salary_deduction_percent": data.salary_deduction_percent / 100,
        "overdue_penalty_days": overdue_days,
        "is_doubled_rate": False,
        "overdue_since": None,
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_payment": None,
        "next_payment_due": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
    }
    
    marked = await db.businesses.update_one({"id":data.collateral_business_id, "on_sale":{"$ne":True}},
        {"$set":{"last_credit_id":credit["id"]}})
    if not marked.modified_count:
        raise HTTPException(409, "collateral_changed")
    await wallet.transfer(db, op, "real", fund, wallet.user(user["id"]), data.amount,
                          "credit_issued", credit["id"])
    await db.credits.insert_one(credit)
    if not is_bank:
        await ledger.record(db, "credit_issued", data.amount, user_id=user["id"], ref=credit["id"], note=lender_name)
    credit_tx = {
        "id": str(uuid.uuid4()),
        "type": "credit_taken",
        "user_id": user.get("id", ""),
        "amount_ton": data.amount,
        "amount_city": data.amount * 1000,
        "description": f"Получение кредита от {lender_name}. Залог: {biz_type}",
        "credit_id": credit["id"],
        "lender_name": lender_name,
        "interest_rate": interest_rate,
        "total_debt": total_debt,
        "status": "completed",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.transactions.insert_one(credit_tx)
    
    logger.info(f"Credit issued: {data.amount} GRAM to {user.get('username')} from {lender_name}")
    
    return {
        "status": "approved",
        "credit_id": credit["id"],
        "amount": credit["amount"],
        "total_debt": credit["total_debt"],
        "interest_rate": interest_rate,
        "salary_deduction": data.salary_deduction_percent,
        "collateral": biz_type,
    }


@api_router.get("/credit/my-loans")
async def get_my_loans(current_user: User = Depends(get_current_user)):
    """Get user's active and past loans"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        return {"loans": [], "total_debt": 0}
    
    or_conds = [{"borrower_id": uid} for uid in ui["ids"]]
    or_conds.extend([{"borrower_wallet": uid} for uid in ui["ids"]])
    
    loans = await db.credits.find(
        {"$or": or_conds},
        {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    
    total_debt = sum(l.get("remaining", 0) for l in loans if l.get("status") in ["active", "overdue"])
    
    return {
        "loans": loans,
        "total_debt": round(total_debt, 2),
        "active_count": sum(1 for l in loans if l.get("status") in ["active", "overdue"]),
    }


@api_router.get("/credit/sale-deduction-estimate")
async def credit_sale_deduction_estimate(
    amount: float,
    current_user: User = Depends(get_current_user),
):
    """
    Lightweight estimator the UI calls before confirming a listing.

    Given a prospective sale amount (after taxes), returns how much would
    be withheld for credit repayment per active credit. Used by the listing
    forms to display: "X% from this sale (~Y TON) will go to credit repayment".
    """
    ui = await get_user_identifiers(current_user)
    user = ui.get("user") or {}
    return await estimate_credit_deduction(
        db,
        user.get("id"),
        max(0.0, float(amount or 0)),
        seller_wallet=user.get("wallet_address"),
    )


@api_router.post("/credit/repay/{credit_id}")
async def repay_credit(credit_id: str, request_id: str, amount: float = 0, current_user: User = Depends(get_current_user)):
    if amount != 0:
        loan_funding.units(amount)
    return await atomic.once(db, "loan_repay", current_user.id, request_id, [credit_id,amount],
        lambda store, op: _repay_credit(store,credit_id,amount,current_user))


async def _repay_credit(db, credit_id, amount, current_user):
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    user = ui["user"]
    
    credit = await db.credits.find_one({"id": credit_id, "status": {"$in": ["active", "overdue"]}}, {"_id": 0})
    if not credit:
        raise HTTPException(status_code=404, detail="Кредит не найден")
    
    if credit.get("borrower_id") not in ui["ids"] and credit.get("borrower_wallet") not in ui["ids"]:
        raise HTTPException(status_code=403, detail="Это не ваш кредит")
    
    remaining = credit.get("remaining", 0)
    pay_amount = min(amount if amount > 0 else remaining, remaining)
    
    if user.get("balance_ton", 0) < pay_amount:
        raise HTTPException(status_code=400, detail="Недостаточно средств")
    
    if credit.get("contract_version") == 2:
        if credit["borrower_id"] != user["id"]:
            raise HTTPException(403,"borrower_required")
        return await loan_funding.collect(db, credit, pay_amount, datetime.now(timezone.utc).isoformat(), "manual")
    paid = await debit_user_split({"id": user["id"]}, pay_amount, use_bonus=False)
    if not paid["ok"]:
        raise HTTPException(400, "insufficient_available_balance")
    pay_amount = paid["from_real"]
    new_remaining = round(remaining - pay_amount, 6)
    new_paid = round(credit.get("paid", 0) + pay_amount, 6)

    update = {
        "$set": {
            "remaining": new_remaining,
            "paid": new_paid,
            "last_payment": datetime.now(timezone.utc).isoformat(),
        }
    }
    
    if new_remaining <= 0:
        update["$set"]["status"] = "paid"
        update["$set"]["remaining"] = 0
    else:
        from core.seizure import credit_payment_clears_overdue
        update["$set"].update(credit_payment_clears_overdue(credit, new_remaining))
    
    await db.credits.update_one({"id": credit_id}, update)

    # Block C: split repayment — interest first to the bank owner, then the
    # principal to the government (sink).
    interest_total = round(float(credit.get("amount") or 0) * float(credit.get("interest_rate") or 0), 6)
    interest_paid_so_far = float(credit.get("paid") or 0)  # paid BEFORE this txn
    interest_remaining = max(0.0, interest_total - interest_paid_so_far)
    interest_part = round(min(interest_remaining, pay_amount), 6)
    principal_part = round(max(0.0, pay_amount - interest_part), 6)

    # Record repayment transaction in history
    repay_tx = {
        "id": str(uuid.uuid4()),
        "type": "credit_payment",
        "user_id": user.get("id", ""),
        "amount_ton": -pay_amount,
        "amount_city": -pay_amount * 1000,
        "description": f"Погашение кредита ({credit.get('lender_name', '')})",
        "credit_id": credit_id,
        "status": "completed",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "details": {
            "lender_type": credit.get("lender_type"),
            "lender_name": credit.get("lender_name") or "",
            "credit_remaining_after": max(0.0, new_remaining),
        },
    }
    await db.transactions.insert_one(repay_tx)

    # Platform ledger: the repayment returns to the platform, except the interest a player-owned bank receives
    _to_platform = pay_amount - (interest_part if (credit.get("lender_type") == "bank" and credit.get("lender_id")) else 0.0)
    try:
        import ledger as _ledger
        await _ledger.record(db, "credit_repaid", _to_platform, user_id=user.get("id"), ref=credit_id, operation_id=repay_tx["id"])
    except Exception:
        if atomic.active():
            raise
        pass
    # If bank loan, ONLY the interest portion goes to the bank owner.
    # The principal portion is a sink (i.e. goes to the government / treasury).
    if credit.get("lender_type") == "bank" and credit.get("lender_id") and interest_part > 0:
        await db.users.update_one(
            {"$or": [{"id": credit["lender_id"]}, {"wallet_address": credit["lender_id"]}]},
            {"$inc": {"balance_ton": interest_part}}
        )
    
    return {
        "status": "paid" if new_remaining <= 0 else "partial",
        "paid_amount": pay_amount,
        "remaining": max(0, new_remaining),
    }


@api_router.get("/credit/available-banks")
async def get_credit_banks(current_user: User = Depends(get_current_user)):
    """Get banks available for credit"""
    banks = await db.businesses.find(
        {"business_type": {"$regex": "bank"}, "durability": {"$gte": 50}},
        {"_id": 0}
    ).to_list(20)
    
    result = []
    for bank in banks:
        settings = await db.credit_bank_settings.find_one({"bank_id": bank["id"]}, {"_id": 0})
        result.append({
            "bank_id": bank["id"],
            "owner": bank.get("owner", ""),
            "level": bank.get("level", 1),
            "interest_rate": min(settings.get("interest_rate", 0.20) if settings else 0.20, 0.40),
            "overdue_penalty_days": settings.get("overdue_penalty_days", 3) if settings else 3,
        })
    
    return {"banks": result}


# ==================== BANK OWNER SETTINGS (Block A) ====================

class BankSettingsRequest(BaseModel):
    business_id: str
    interest_rate_percent: int  # credit interest, integer 0-40 (%)
    instant_fee_percent: int    # instant-withdrawal fee, integer 0-5 (%)


def _is_bank_business(business: dict) -> bool:
    """True if the business is a bank (supports instant withdrawal / credit)."""
    if not business:
        return False
    cfg = BUSINESSES.get(business.get("business_type"), {})
    return bool(cfg.get("instant_withdrawal")) or business.get("business_type") == "gram_bank"


@api_router.get("/bank/settings/{business_id}")
async def get_bank_settings(business_id: str, current_user: User = Depends(get_current_user)):
    """Return the owner-configurable settings for a bank business."""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    bank = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not bank:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    if not is_owner(bank, ui["ids"]):
        raise HTTPException(status_code=403, detail="Это не ваш бизнес")
    if not _is_bank_business(bank):
        raise HTTPException(status_code=400, detail="Это не банк")

    settings = await db.credit_bank_settings.find_one({"bank_id": business_id}, {"_id": 0})
    interest_rate = settings.get("interest_rate", 0.20) if settings else 0.20
    instant_fee = settings.get("instant_fee", BankingSystem.INSTANT_FEE) if settings else BankingSystem.INSTANT_FEE
    return {
        "business_id": business_id,
        "reserve": await loan_funding.available(db, loan_funding.bank_pool(business_id, current_user.id)),
        "interest_rate_percent": int(round(min(max(interest_rate, 0), 0.40) * 100)),
        "instant_fee_percent": int(round(min(max(instant_fee, 0), 0.05) * 100)),
        "max_interest_percent": 40,
        "max_instant_fee_percent": 5,
    }


@api_router.post("/bank/settings")
async def set_bank_settings(data: BankSettingsRequest, current_user: User = Depends(get_current_user)):
    """Owner of a bank sets credit interest (0-40%) and instant-withdrawal fee (0-5%)."""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    bank = await db.businesses.find_one({"id": data.business_id}, {"_id": 0})
    if not bank:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    if not is_owner(bank, ui["ids"]):
        raise HTTPException(status_code=403, detail="Это не ваш бизнес")
    if not _is_bank_business(bank):
        raise HTTPException(status_code=400, detail="Это не банк")

    try:
        interest_pct = int(data.interest_rate_percent)
        instant_pct = int(data.instant_fee_percent)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Проценты должны быть целыми числами")

    if interest_pct < 0 or interest_pct > 40:
        raise HTTPException(status_code=400, detail="Процент по кредиту должен быть от 0 до 40")
    if instant_pct < 0 or instant_pct > 5:
        raise HTTPException(status_code=400, detail="Комиссия за мгновенный вывод должна быть от 0 до 5")

    await db.credit_bank_settings.update_one(
        {"bank_id": data.business_id},
        {"$set": {
            "bank_id": data.business_id,
            "owner_id": ui["primary_id"],
            "interest_rate": round(interest_pct / 100.0, 4),
            "instant_fee": round(instant_pct / 100.0, 4),
            "overdue_penalty_days": (await db.credit_bank_settings.find_one({"bank_id": data.business_id}, {"_id": 0}) or {}).get("overdue_penalty_days", 3),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
        upsert=True,
    )
    return {
        "status": "ok",
        "interest_rate_percent": interest_pct,
        "instant_fee_percent": instant_pct,
    }
