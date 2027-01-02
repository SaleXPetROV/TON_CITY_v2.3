"""Instant withdrawals and the other bank services of a player."""
import os
import asyncio
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import Field, BaseModel

from game_systems import BankingSystem
from core.helpers import nz_or
from core import loan_funding
from api.access import get_current_user
from api.base import ALGORITHM, SECRET_KEY, db, logger
from api.catalog import MIN_WITHDRAWAL, get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== WAREHOUSE ROUTES ====================

@api_router.get("/warehouses/rentals", include_in_schema=False)
@api_router.post("/warehouses/create-rental", include_in_schema=False)
@api_router.post("/warehouses/rent/{rental_id}", include_in_schema=False)
async def retired_warehouse_rental(current_user: User = Depends(get_current_user)):
    """Old storage listings have no settlement service. Business rentals use rental.py."""
    raise HTTPException(410, "LEGACY_WAREHOUSE_RENTAL_DISABLED")


# ==================== BANKING ROUTES ====================

@api_router.get("/banks")
async def get_available_banks():
    """Get banks available for instant withdrawal"""
    banks = await db.businesses.find(
        {"business_type": "gram_bank", "durability": {"$gte": 50}},
        {"_id": 0}
    ).to_list(20)
    
    result = BankingSystem.get_available_banks(banks)
    # Override fee_rate with each bank's owner-configured value (Block A/B).
    for b in result:
        settings = await db.credit_bank_settings.find_one({"bank_id": b.get("id")}, {"_id": 0})
        if settings and settings.get("instant_fee") is not None:
            b["fee_rate"] = round(min(float(settings["instant_fee"]), 0.05), 4)
    return {"banks": result}

class InstantWithdrawRequest(BaseModel):
    amount: float = Field(gt=0, allow_inf_nan=False, multiple_of=0.000001)
    bank_id: str
    totp_code: Optional[str] = None
    withdraw_pk_token: Optional[str] = None  # Required when user has at least one passkey registered
    tg_biometry_token: Optional[str] = None  # Telegram Mini App biometric token
    tg_init_data: Optional[str] = None  # Telegram PC: раз валидирован → passkey не требуется
    visitor_id: Optional[str] = None
    turnstile_token: Optional[str] = None

@api_router.post("/withdraw/instant")
async def instant_withdrawal(
    data: InstantWithdrawRequest,
    current_user: User = Depends(get_current_user)
):
    """Create instant withdrawal via bank"""
    amount = data.amount
    bank_id = data.bank_id
    totp_code = data.totp_code
    
    from core.i18n_messages import wmsg
    _lang = getattr(current_user, "language", None) or "en"

    if amount < MIN_WITHDRAWAL:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "min_withdrawal", min_amount=MIN_WITHDRAWAL))
    
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "user_not_found"))
    user = ui["user"]
    _lang = user.get("language") or _lang
    
    # Check if withdrawal is admin-blocked
    blocked_until = user.get("withdrawal_blocked_until") or user.get("withdraw_lock_until")
    if blocked_until:
        try:
            if isinstance(blocked_until, str):
                bu = datetime.fromisoformat(blocked_until.replace("Z", "+00:00"))
            else:
                bu = blocked_until
            if bu.tzinfo is None:
                bu = bu.replace(tzinfo=timezone.utc)
            if bu > datetime.now(timezone.utc):
                raise HTTPException(status_code=403, detail=wmsg(_lang, "withdrawal_blocked"))
        except HTTPException:
            raise
        except Exception:
            pass
    # security hold: a new payout wallet / passkey pauses withdrawals for a while (core/security_hold.py)
    from core.security_hold import active_hold as _active_hold
    _hold = _active_hold(user)
    if _hold:
        raise HTTPException(status_code=403, detail=wmsg(_lang, "security_hold", until=_hold.strftime("%Y-%m-%d %H:%M")))
    
    # Check 2FA requirement
    totp_secret = user.get("two_factor_secret") or user.get("totp_secret")
    is_2fa_enabled = user.get("is_2fa_enabled", False)
    passkey_count = await db.passkeys.count_documents({"user_id": user.get("id")})
    has_passkey = passkey_count > 0
    has_tg_biometry = bool(user.get("tg_biometry_tokens") and len(user.get("tg_biometry_tokens", [])) > 0)

    if not is_2fa_enabled and not has_passkey and not has_tg_biometry:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "enable_2fa"))

    # Telegram Mini App biometric path — Face ID / fingerprint inside TG.
    tg_bio_ok = False
    if has_tg_biometry and getattr(data, "tg_biometry_token", None):
        from routes.tg_biometry import verify_withdraw_biometry_token
        tg_bio_ok = verify_withdraw_biometry_token(
            data.tg_biometry_token, user.get("id"), SECRET_KEY, ALGORITHM
        )

    # Telegram PC / Desktop / Web: WebAuthn passkey недоступен в WebView. По
    # ТЗ разрешаем вывод по одному лишь 2FA, если клиент передал свежий
    # initData, подпись валидна и telegram_id совпадает со связанным.
    tg_pc_verified = False
    if getattr(data, "tg_init_data", None):
        try:
            from auth_handler import verify_telegram_init_data
            _bot_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
            if _bot_token:
                _tg_user = verify_telegram_init_data(data.tg_init_data, _bot_token)
                _linked = str(user.get("telegram_id") or user.get("telegram_user_id") or "")
                if _tg_user and _linked and str(_tg_user.get("id")) == _linked:
                    tg_pc_verified = True
        except Exception:
            tg_pc_verified = False

    # When the user has a passkey registered, /withdraw/instant additionally
    # requires a fresh passkey assertion (see /withdraw description) — unless
    # they authenticated via Telegram biometry OR come from Telegram PC.
    if has_passkey and not tg_bio_ok and not tg_pc_verified:
        if not data.withdraw_pk_token:
            raise HTTPException(status_code=400, detail="passkey_required")
        wpk = await db.withdraw_pk_tokens.find_one_and_delete({"_id": data.withdraw_pk_token})
        if not wpk:
            raise HTTPException(status_code=401, detail="passkey_token_invalid")
        if wpk.get("user_id") != user.get("id"):
            raise HTTPException(status_code=403, detail="passkey_token_user_mismatch")
        exp = wpk.get("expires_at")
        if exp:
            if isinstance(exp, str):
                try:
                    exp = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                except Exception:
                    exp = None
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp and exp < datetime.now(timezone.utc):
                raise HTTPException(status_code=401, detail="passkey_token_expired")

    # Verify 2FA code if user has TOTP enabled AND biometry did not authorize.
    if is_2fa_enabled and totp_secret and not tg_bio_ok:
        if not totp_code:
            raise HTTPException(status_code=400, detail=wmsg(_lang, "enter_2fa"))

        import pyotp
        from security.totp_crypto import decrypt_secret
        totp = pyotp.TOTP(decrypt_secret(totp_secret))
        # Увеличен valid_window до 3 для мобильных устройств с возможной рассинхронизацией времени
        if not totp.verify(totp_code.strip(), valid_window=3):
            raise HTTPException(status_code=400, detail=wmsg(_lang, "invalid_2fa"))
    
    # Check if user has wallet connected
    wallet_address = user.get("wallet_address")
    if not wallet_address:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "connect_wallet"))
    
    balance = user.get("balance_ton", 0)
    if balance < amount:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "insufficient_simple"))
    
    # Subtract tender escrow (frozen $CITY converted to TON). Uses the
    # reconciled value so a drifted counter with no active contracts reads 0.
    from frozen_tenders import effective_frozen_city
    frozen_city = await effective_frozen_city(db, user)
    frozen_ton_locked = frozen_city / 1000.0

    total_debt = await loan_funding.outstanding_hold(db, user)
    available = balance - total_debt - frozen_ton_locked
    
    if available < amount:
        parts = [f"баланс {balance:.2f}"]
        if total_debt > 0:
            parts.append(f"долг {total_debt:.2f}")
        if frozen_ton_locked > 0:
            parts.append(f"заморожено в контрактах {frozen_ton_locked:.4f}")
        breakdown = " − ".join(parts)
        if available <= 0:
            raise HTTPException(status_code=400, detail=f"Вывод заблокирован: доступно 0 GRAM ({breakdown}).")
        raise HTTPException(status_code=400, detail=f"Максимальная сумма вывода: {available:.4f} GRAM ({breakdown})")
    
    # Verify bank
    bank = await db.businesses.find_one({"id": bank_id}, {"_id": 0})
    can_process, reason = BankingSystem.can_process_instant(bank, amount)
    
    if not can_process:
        error_msgs = {
            "no_bank_selected": wmsg(_lang, "bank_not_selected"),
            "not_a_bank": wmsg(_lang, "not_a_bank"),
            "bank_durability_low": wmsg(_lang, "bank_durability_low"),
        }
        raise HTTPException(status_code=400, detail=error_msgs.get(reason, wmsg(_lang, "bank_error")))
    
    # Read the bank's configurable instant-withdrawal fee (Block A/B), capped 5%.
    bank_settings = await db.credit_bank_settings.find_one({"bank_id": bank_id}, {"_id": 0})
    instant_fee_rate = min(
        (bank_settings.get("instant_fee", BankingSystem.INSTANT_FEE) if bank_settings else BankingSystem.INSTANT_FEE),
        0.05,
    )

    # Create withdrawal
    withdrawal = BankingSystem.create_withdrawal_request(
        wallet_address,
        amount,
        "instant",
        instant_fee_rate=instant_fee_rate,
    )
    withdrawal["bank_id"] = bank_id
    withdrawal["bank_owner"] = bank.get("owner")
    withdrawal["bank_owner_username"] = bank.get("owner_username")
    withdrawal["bank_fee_rate"] = instant_fee_rate
    withdrawal["type"] = "withdrawal"  # For transaction history
    withdrawal["amount"] = -amount  # Negative - money leaving
    withdrawal["description"] = f"Мгновенный вывод {amount} GRAM через банк"
    
    # NOTE (Block B): the bank fee is NOT paid here. It is held by the platform
    # (admin) and only transferred to the bank owner once the on-chain payout
    # succeeds (see process_instant_withdrawal_async). On failure the full
    # amount is refunded to the user and the bank receives nothing.
    bank_fee = withdrawal["bank_fee"]
    
    # Store withdrawal with instant type and user info
    withdrawal_doc = {
        **withdrawal, 
        "tx_type": "instant_withdrawal",
        "user_id": user.get("id"),
        "user_username": user.get("username") or user.get("display_name") or "Unknown",
        "user_raw_address": user.get("raw_address") or user.get("wallet_address") or ""
    }
    from core.balance import submit_withdrawal
    paid = await submit_withdrawal(db, user["id"], amount, withdrawal_doc)
    new_balance = paid["balance_ton"]
    
    # Try to process instantly in background
    asyncio.create_task(process_instant_withdrawal_async(withdrawal["id"]))
    
    return {
        "status": "pending",
        "withdrawal_id": withdrawal["id"],
        "type": "instant",
        "amount": amount,
        "net_amount": withdrawal["net_amount"],
        "bank_fee": bank_fee,
        "platform_commission": withdrawal["platform_commission"],
        "new_balance": new_balance,
        "message": "Вывод обрабатывается автоматически"
    }

async def process_instant_withdrawal_async(withdrawal_id: str):
    """Background task: pay an instant (bank) withdrawal out — through withdrawals.approve, the ONE payout
    implementation (same safety rules as the admin approval and the standard auto-payout)."""
    import withdrawals as _wd
    try:
        await asyncio.sleep(2)  # Small delay
        r = await _wd.approve(db, withdrawal_id, auto=True)
        logger.info(f"✅ Instant withdrawal {withdrawal_id} completed: {r.get('hash')}")
    except _wd.WithdrawalError as e:
        logger.warning(f"Instant withdrawal {withdrawal_id} not paid: {e.detail}")
    except Exception as e:
        logger.error(f"Error in instant withdrawal task: {e}")

@api_router.get("/withdrawals/queue")
async def get_withdrawal_queue(current_user: User = Depends(get_current_user)):
    """Get user's withdrawal queue"""
    withdrawals = await db.transactions.find(
        {
            "$or": nz_or([{"user_wallet": current_user.wallet_address}, {"user_id": current_user.id}]),
            "tx_type": {"$in": ["withdrawal", "instant_withdrawal"]}
        },
        {"_id": 0}
    ).sort("created_at", -1).to_list(20)
    
    return {"withdrawals": withdrawals}
