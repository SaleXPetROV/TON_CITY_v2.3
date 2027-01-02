"""Withdrawal requests of players."""
import os
import uuid
import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends

from telegram_bot import get_telegram_bot
from api.access import get_current_admin, get_current_user
from api.base import ALGORITHM, SECRET_KEY, db, logger, to_user_friendly
from api.catalog import WITHDRAWAL_COMMISSION
from api.models import User, WithdrawRequest
from api.my_businesses import get_user_active_buffs_all

api_router = APIRouter(prefix="/api")


# ==================== WITHDRAWAL ROUTES ====================

@api_router.post("/withdraw")
async def create_withdraw(
    data: WithdrawRequest,
    current_user: User = Depends(get_current_user)
):
    # Search user by wallet_address or email
    user = await db.users.find_one({"id": current_user.id})   # by id: Telegram-only players have no wallet / email
    if not user:
        user = await db.users.find_one({"id": current_user.id})

    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    from core.i18n_messages import wmsg
    _lang = user.get("language") or "en"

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
    # Discover passkeys in the dedicated collection (the `passkeys` array on
    # the user doc is unused by the new security flow).
    passkey_count = await db.passkeys.count_documents({"user_id": user["id"]})
    has_passkey = passkey_count > 0
    has_tg_biometry = bool(user.get("tg_biometry_tokens") and len(user.get("tg_biometry_tokens", [])) > 0)

    if not is_2fa_enabled and not has_passkey and not has_tg_biometry:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "enable_2fa"))

    # Telegram Mini App biometric path — Face ID / fingerprint inside TG.
    # If the client sent a fresh `tg_biometry_token`, verify it. On success
    # we skip the WebAuthn passkey assertion AND the TOTP prompt (biometry
    # already re-authenticated the user on their device).
    tg_bio_ok = False
    if has_tg_biometry and getattr(data, "tg_biometry_token", None):
        from routes.tg_biometry import verify_withdraw_biometry_token
        tg_bio_ok = verify_withdraw_biometry_token(
            data.tg_biometry_token, user["id"], SECRET_KEY, ALGORITHM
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

    # If user has a passkey registered, withdrawal requires a fresh passkey
    # assertion IN ADDITION to the TOTP code (when 2FA on). The frontend
    # obtains `withdraw_pk_token` via /api/security/passkey/withdraw/start
    # and .../verify, and passes it here.
    if has_passkey and not tg_bio_ok and not tg_pc_verified:
        if not data.withdraw_pk_token:
            raise HTTPException(status_code=400, detail="passkey_required")
        # Single-use: pop and check expiry atomically.
        wpk = await db.withdraw_pk_tokens.find_one_and_delete({"_id": data.withdraw_pk_token})
        if not wpk:
            raise HTTPException(status_code=401, detail="passkey_token_invalid")
        if wpk.get("user_id") != user["id"]:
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
        if not data.totp_code:
            raise HTTPException(status_code=400, detail=wmsg(_lang, "enter_2fa"))

        import pyotp
        from security.totp_crypto import decrypt_secret
        totp = pyotp.TOTP(decrypt_secret(totp_secret))
        # Увеличен valid_window до 3 для мобильных устройств с возможной рассинхронизацией времени
        if not totp.verify(data.totp_code.strip() if data.totp_code else "", valid_window=3):
            raise HTTPException(status_code=400, detail=wmsg(_lang, "invalid_2fa"))
    
    # Check if user has a wallet connected
    wallet_address = user.get("wallet_address")
    if not wallet_address:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "connect_wallet"))

    if data.amount <= 0:
        raise HTTPException(status_code=400, detail=wmsg(_lang, "invalid_amount"))

    from frozen_tenders import effective_frozen_city
    frozen_city = await effective_frozen_city(db, user)
    frozen_ton = frozen_city / 1000.0
    balance_ton = float(user.get("balance_ton", 0) or 0)
    available_for_withdraw = max(0.0, balance_ton - frozen_ton)
    if data.amount > available_for_withdraw + 1e-9:
        raise HTTPException(
            status_code=400,
            detail=wmsg(_lang, "insufficient_funds", balance=balance_ton, frozen=frozen_ton, available=available_for_withdraw),
        )

    commission_rate = WITHDRAWAL_COMMISSION
    # Apply withdrawal fee buffs: tax_break (patron, 0.83) × gateway_code (resource, 0.75) — MULTIPLICATIVE
    # Combo: 3% × 0.83 × 0.75 = 1.87% ; solo patron = 2.49% ; solo resource = 2.25%.
    try:
        user_buffs = await get_user_active_buffs_all(user.get("id") or user.get("_id"))
        for b in user_buffs:
            eff = (b or {}).get("effect") or {}
            if eff.get("type") == "withdrawal_fee_multiplier":
                try:
                    commission_rate *= float(eff.get("value", 1.0))
                except (TypeError, ValueError):
                    pass
    except Exception as _e:
        logger.warning(f"withdrawal: buff lookup failed: {_e}")
    commission = round(data.amount * commission_rate, 6)
    net_amount = round(data.amount - commission, 6)

    # Преобразуем адрес в friendly формат для отображения
    raw_address = user.get("raw_address") or wallet_address
    display_address = to_user_friendly(wallet_address) if wallet_address else wallet_address

    withdrawal = {
        "id": str(uuid.uuid4()),
        "type": "withdrawal",  # Correct type for transaction history
        "tx_type": "withdrawal",
        "user_id": user.get("id"),
        "user_username": user.get("username"),
        "user_wallet": wallet_address,
        "user_raw_address": raw_address,
        "to_address": raw_address,
        "to_address_display": display_address,
        "from_address_display": display_address,
        "amount": -data.amount,  # Negative - money leaving account
        "amount_ton": data.amount,
        "commission": commission,
        "net_amount": net_amount,
        "description": f"Вывод {data.amount} GRAM на {display_address[:12]}...",
        "status": "pending",
        "tx_hash": None,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    # Founder Pass investors: withdrawal speed perk — «instant» is sent automatically right away,
    # «h12» automatically within 12 hours (the admin can still approve earlier), the rest — standard 24 h.
    _wd_speed = "standard"
    try:
        import founder_pass as _fp_wd
        _wd_speed = (await _fp_wd.user_perks(db, user.get("id"))).get("withdraw_speed") or "standard"
    except Exception as _e:
        logger.debug(f"withdraw speed perk: {_e}")
    _now_wd = datetime.now(timezone.utc)
    if _wd_speed == "instant":
        withdrawal.update({"priority": "instant", "auto_after": _now_wd.isoformat()})
    elif _wd_speed == "h12":
        withdrawal.update({"priority": "h12", "auto_after": (_now_wd + timedelta(hours=12)).isoformat()})
    withdrawal["deadline_at"] = (_now_wd + timedelta(hours=0 if _wd_speed == "instant" else 12 if _wd_speed == "h12" else 24)).isoformat()

    from core.balance import submit_withdrawal
    paid = await submit_withdrawal(db, user["id"], data.amount, {**withdrawal, "tx_type": "withdrawal"})
    new_balance = paid["balance_ton"]

    # Уведомить админа о новой заявке через Telegram
    try:
        bot = get_telegram_bot()
        if bot:
            await bot.notify_admin_new_withdrawal({
                **withdrawal,
                "user_username": user.get("username", "Unknown")
            })
    except Exception as e:
        logger.warning(f"Failed to notify admin about new withdrawal: {e}")
    
    # In-app + telegram notification (user receives confirmation)
    try:
        from core.notify import notify_user
        await notify_user(
            db, user,
            title="📤 Заявка на вывод создана",
            message=(
                f"✅ Ваша заявка на вывод <b>{data.amount:.4f} GRAM</b> принята.\n\n"
                f"⏳ Вы получите уведомление после обработки администратором."
            ),
            type_key="withdrawal_pending",
            priority="info",
            payload={"tx_id": withdrawal.get("id"), "amount": data.amount},
            add_home_button=True,
            i18n_key="withdrawal_pending",
            i18n_vars={"amount": f"{data.amount:.4f}"},
        )
    except Exception as _e:
        logger.warning(f"withdrawal_pending notify failed: {_e}")

    if _wd_speed == "instant":                    # investor: send it now, in the background
        try:
            import background_tasks as _bt_wd
            asyncio.create_task(_bt_wd.process_auto_withdrawals())
        except Exception as _e:
            logger.warning(f"instant investor withdrawal trigger failed: {_e}")

    return {
        "priority": _wd_speed,
        "deadline_at": withdrawal.get("deadline_at"),
        "status": "pending",
        "withdrawal_id": withdrawal["id"],
        "net_amount": net_amount,
        "to_address": display_address,
        "to_address_raw": raw_address,
        "new_balance": new_balance
    }

@api_router.post("/admin/withdrawals/{withdraw_id}/reject", include_in_schema=False)
async def retired_withdrawal_reject(admin: User = Depends(get_current_admin)):
    """Active panel and Telegram requests share withdrawals.reject on transactions."""
    raise HTTPException(410, "LEGACY_WITHDRAWAL_DISABLED")
