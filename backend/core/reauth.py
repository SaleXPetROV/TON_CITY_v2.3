"""Re-authentication for sensitive actions (e.g. adding a passkey — a withdrawal factor).

A valid session is not enough: the player confirms with the account password OR a current 2FA code.
Accounts with neither (wallet / Telegram only) have nothing to confirm with — for them the security hold +
notification (core/security_hold.py) is the protection.
Wrong answers are limited (MAX_FAILS per WINDOW_MIN) so the check cannot be brute-forced.
Errors are stable codes the frontend translates: reauth_required / reauth_invalid / reauth_locked.
"""
from typing import Any, Dict, Optional

from fastapi import HTTPException

from core.attempts import MAX_FAILS, WINDOW_MIN  # noqa: F401  (re-exported for callers/tests)


def can_reauth(user_doc: Dict[str, Any]) -> bool:
    return bool(user_doc.get("hashed_password")) or bool(user_doc.get("is_2fa_enabled") and user_doc.get("two_factor_secret"))


def _check(user_doc: Dict[str, Any], secret: str) -> bool:
    secret = (secret or "").strip()
    if not secret:
        return False
    if user_doc.get("is_2fa_enabled") and user_doc.get("two_factor_secret") and secret.isdigit() and len(secret) == 6:
        try:
            import pyotp
            from security.totp_crypto import decrypt_secret
            if pyotp.TOTP(decrypt_secret(user_doc["two_factor_secret"])).verify(secret, valid_window=1):
                return True
        except Exception:
            pass
    if user_doc.get("hashed_password"):
        try:
            from auth_handler import pwd_context
            return bool(pwd_context.verify(secret, user_doc["hashed_password"]))
        except Exception:
            return False
    return False


async def require_reauth(db, user_doc: Dict[str, Any], secret: Optional[str]) -> None:
    if not can_reauth(user_doc):
        return
    from core.attempts import ensure_not_locked, record_fail, clear
    ensure_not_locked(user_doc, "reauth_fails", "reauth_locked")
    if not secret:
        raise HTTPException(status_code=401, detail="reauth_required")
    if _check(user_doc, secret):
        await clear(db, user_doc, "reauth_fails")
        return
    await record_fail(db, user_doc, "reauth_fails")
    raise HTTPException(status_code=401, detail="reauth_invalid")
