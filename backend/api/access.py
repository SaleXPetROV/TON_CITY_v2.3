"""Who is calling: the current player, the admin, 2FA and admin scopes."""
from typing import Optional
from datetime import datetime

from fastapi import HTTPException, Request, Depends
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ValidationError
from jwt import PyJWTError as JWTError

from core import signed_in
from core.auth_tokens import find_user_by_sub as _find_user_by_sub, decode_access_token as _decode_access_token
from auth_cookie import CookieOrBearer
from api.base import ADMIN_WALLET, ALGORITHM, SECRET_KEY, db, logger
from api.catalog import TIER1_RESOURCES
from api.models import User


security = CookieOrBearer(auto_error=False)
oauth2_scheme = CookieOrBearer(auto_error=True)

# ========================== AUTH ===========================

class EmailRegister(BaseModel):
    email: str
    password: str
    username: str

class WalletAuth(BaseModel):
    address: str
    public_key: Optional[str] = None
    username: Optional[str] = None

def _coerce_user_doc(doc: dict) -> dict:
    """Coerce drifted Mongo values to the types the `User` model expects.

    Long-lived accounts accumulate slightly "off" values (xp stored as a float,
    balance_ton as '' or a non-numeric string, a list field stored as None…).
    `User(**doc)` would then raise `ValidationError` INSIDE get_current_user —
    which is not a JWTError, so it escaped the handler and surfaced as a generic
    HTTP 500 'internal error' on EVERY authenticated endpoint (e.g.
    /api/my/businesses). Sanitizing here makes auth resilient for all accounts.
    """
    d = dict(doc)

    def _f(v, default=0.0):
        try:
            if v is None or v == "":
                return default
            return float(v)
        except (ValueError, TypeError):
            return default

    def _i(v, default=0):
        try:
            if v is None or v == "":
                return default
            return int(float(v))
        except (ValueError, TypeError):
            return default

    for k in ("balance_ton", "bonus_balance", "total_turnover", "total_income"):
        if k in d:
            d[k] = _f(d.get(k), 0.0)
    if "xp" in d:
        d["xp"] = _i(d.get("xp"), 0)
    for k in ("plots_owned", "businesses_owned", "roles"):
        if k in d and not isinstance(d.get(k), list):
            d[k] = []
    if d.get("is_active_investor") is not None and not isinstance(d.get("is_active_investor"), bool):
        d["is_active_investor"] = bool(d.get("is_active_investor"))
    # datetime fields: drop unparseable values so the model default applies.
    for k in ("created_at", "last_login"):
        v = d.get(k)
        if v is not None and not isinstance(v, (str, datetime)):
            d.pop(k, None)
    return d


async def get_current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)):
    if not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        # only a LOGIN token opens the account (not the 2FA pre-auth / biometry / support tokens)
        payload = _decode_access_token(credentials.credentials, SECRET_KEY, ALGORITHM)
        identifier: str = payload.get("sub")
        if not identifier:
            raise HTTPException(status_code=401, detail="Invalid token")
        token_sid = payload.get("sid")
        
        # exactly ONE account for this subject (an ambiguous subject — nickname == someone's e-mail — is refused)
        user_doc = await _find_user_by_sub(db, identifier)
        
        if not user_doc:
            raise HTTPException(status_code=404, detail="Пользователь не найден")

        # Мульти-аккаунты по IP: remember (player, IP) of this request (background, at most once per 15 min)
        # a blocked player keeps only the app shell (to see why) and the support chat
        import ip_watch as _ipw
        _ipw.guard(db, user_doc)

        # Backfill composite-balance / starter fields for every account (idempotent).
        # Spec: at account creation assign a random produced Tier-1 resource and a
        # DISTINCT consumed Tier-1 resource, and initialise bonus/investor fields.
        _starter_set = {}
        if not user_doc.get("id"):
            # Legacy wallet/Telegram drafts were created without a stable uuid
            # `id`. Backfill one so business.owner (=id) always maps back to the
            # account — otherwise trial accrual & other id-keyed lookups fail.
            import uuid as _uuid_bf
            _starter_set["id"] = str(_uuid_bf.uuid4())
            user_doc["id"] = _starter_set["id"]
        if user_doc.get("bonus_balance") is None:
            _starter_set["bonus_balance"] = 0.0
        if user_doc.get("is_active_investor") is None:
            _starter_set["is_active_investor"] = False
        if not user_doc.get("produced_resource_id") or not user_doc.get("consumed_resource_id"):
            import random as _rnd
            prod = _rnd.choice(TIER1_RESOURCES)
            cons = _rnd.choice([r for r in TIER1_RESOURCES if r != prod])
            _starter_set["produced_resource_id"] = prod
            _starter_set["consumed_resource_id"] = cons
            user_doc["produced_resource_id"] = prod
            user_doc["consumed_resource_id"] = cons
        if _starter_set:
            await db.users.update_one({"_id": user_doc["_id"]}, {"$set": _starter_set})
            user_doc.update({k: v for k, v in _starter_set.items()})
            signed_in.changed()
        
        # NOTE: single-session enforcement intentionally DISABLED — a token
        # keeps working until the user explicitly logs out (no self-kick when
        # another login rotates session_id). See core/dependencies.py.
        current_sid = user_doc.get("session_id")
        if token_sid and not current_sid:
            # User has no recorded session — adopt this one (first request after deploy)
            await db.users.update_one({"_id": user_doc["_id"]}, {"$set": {"session_id": token_sid}})
        
        # Normalize is_admin field to boolean
        if "is_admin" in user_doc:
            if isinstance(user_doc["is_admin"], str):
                user_doc["is_admin"] = user_doc["is_admin"].lower() in ("true", "1", "yes")
            elif not isinstance(user_doc["is_admin"], bool):
                user_doc["is_admin"] = False
        else:
            user_doc["is_admin"] = False
        
        # Auto-grant admin if wallet matches ADMIN_WALLET_ADDRESS from env
        wallet_addr = user_doc.get("wallet_address", "") or user_doc.get("wallet_address_raw", "")
        if ADMIN_WALLET and wallet_addr and (wallet_addr == ADMIN_WALLET or wallet_addr.lower() == ADMIN_WALLET.lower()):
            user_doc["is_admin"] = True
        
        user = User(**_coerce_user_doc(user_doc))
        user._record = {k: v for k, v in user_doc.items() if k != "_id"}
        return user
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
    except ValidationError as ve:
        # Coercion above covers known drift; if the doc is still invalid, log the
        # exact field and fail with a clear message instead of a cryptic 500 that
        # blocks the whole app.
        logger.error("[AUTH] User model still invalid after coercion for %s: %s",
                     locals().get("identifier"), ve)
        raise HTTPException(status_code=422, detail="account data invalid")
    
async def get_current_admin(current_user: User = Depends(get_current_user)):
    # V4: Strict admin check - require is_admin flag OR valid ADMIN_WALLET match
    # S5: Do NOT leak admin-route existence — generic 'Forbidden' message
    if current_user.is_admin:
        return current_user
    if ADMIN_WALLET and current_user.wallet_address and current_user.wallet_address == ADMIN_WALLET:
        return current_user
    raise HTTPException(status_code=403, detail="Forbidden")


# S8: Admin 2FA enforcement for dangerous actions
async def get_current_admin_with_2fa(
    request: Request,
    admin: User = Depends(get_current_admin)
):
    admin_doc = await db.users.find_one({"id": admin.id}, {"_id": 0})
    if not admin_doc and admin.email:
        admin_doc = await db.users.find_one({"email": admin.email}, {"_id": 0})
    if admin_doc and admin_doc.get("is_2fa_enabled") and admin_doc.get("two_factor_secret"):
        code = request.headers.get("X-Admin-TOTP") or request.headers.get("x-admin-totp")
        if not code:
            raise HTTPException(status_code=401, detail="TOTP required for this admin action")
        try:
            import pyotp
            from security.totp_crypto import decrypt_secret
            totp = pyotp.TOTP(decrypt_secret(admin_doc["two_factor_secret"]))
            if not totp.verify(str(code), valid_window=1):
                raise HTTPException(status_code=401, detail="Invalid TOTP code")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=401, detail="Invalid TOTP code")
    return admin

# Alias for compatibility
get_admin_user = get_current_admin


# ==================== F17: RBAC (role-based access control) ====================
# Scopes: "support", "finance", "moderation", "superadmin".
# Backward-compat: a legacy admin (is_admin=true with no explicit roles) is
# treated as "superadmin" so existing accounts keep full access. Granular
# admins get only their assigned scopes.
VALID_SCOPES = {"support", "finance", "moderation", "superadmin"}


async def _resolve_admin_scopes(admin: "User") -> set:
    admin_doc = await db.users.find_one(
        {"id": admin.id}, {"_id": 0, "roles": 1, "is_admin": 1}
    )
    if not admin_doc and admin.email:
        admin_doc = await db.users.find_one(
            {"email": admin.email}, {"_id": 0, "roles": 1, "is_admin": 1}
        )
    roles = set((admin_doc or {}).get("roles") or [])
    # Legacy admin without explicit roles → full access.
    if (admin.is_admin or (admin_doc or {}).get("is_admin")) and not roles:
        roles = {"superadmin"}
    return roles


def require_scope(scope: str):
    """Dependency factory enforcing an RBAC scope on top of admin + 2FA gate.

    Keeps the existing 2FA soft-mode behaviour (via get_current_admin_with_2fa)
    and additionally checks that the admin holds `scope` (or "superadmin").
    """
    async def _dep(admin: "User" = Depends(get_current_admin_with_2fa)) -> "User":
        roles = await _resolve_admin_scopes(admin)
        if "superadmin" in roles or scope in roles:
            return admin
        raise HTTPException(status_code=403, detail="Forbidden")
    return _dep


async def finance_admin(admin: User = Depends(require_scope("finance"))):
    row = await db.users.find_one({"id":admin.id, "is_2fa_enabled":True})
    if not row or not row.get("two_factor_secret"):
        raise HTTPException(403,"admin_2fa_enrollment_required")
    return admin
async def _optional_user(request):
    try:
        auth = request.headers.get("authorization") or ""
        if not auth.lower().startswith("bearer "):
            return None
        from fastapi.security import HTTPAuthorizationCredentials as _HAC
        return await get_current_user(_HAC(scheme="Bearer", credentials=auth.split(" ", 1)[1]))
    except Exception:
        return None
