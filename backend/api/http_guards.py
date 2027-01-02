"""HTTP middleware: admin journal, admin 2FA, session cookie, CSRF, client disconnects."""
import os
import asyncio
import json
from datetime import datetime, timezone

from fastapi import Request
from starlette.responses import JSONResponse as _SAJSONResponse, Response as _StarletteResponse

from core import recipe_versions, signed_in
from core.asgi import Guard, header
from core.token_revocation import is_revoked as _is_revoked
from core.auth_tokens import find_user_by_sub as _find_user_by_sub, decode as _decode_token, \
    decode_access_token as _decode_access_token
from auth_cookie import ACCESS_COOKIE as _ACCESS_COOKIE, CSRF_COOKIE as _CSRF_COOKIE, \
    clear_auth_cookies as _clear_auth_cookies, extract_token as _extract_token, set_auth_cookies as _set_auth_cookies
from api.base import ALGORITHM, SECRET_KEY, db, logger


class SessionGuardMiddleware:
    """A token issued before users.tokens_valid_after is refused for every /api route. Plain ASGI: every request
    passes here."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        signed_in.begin(scope["method"])
        if not scope["path"].startswith("/api/auth/login"):
            # Both places a token may come in are looked at: the handlers take the cookie first (auth_cookie.py), so a
            # revoked token must not pass in the cookie behind some other text in the header.
            auth = header(scope, b"authorization") or ""
            bearer = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else None
            cookie = Request(scope).cookies.get(_ACCESS_COOKIE) if header(scope, b"cookie") else None
            good = None
            if bearer:
                good = await self._state(bearer)
                if good is False:
                    return await self._ended(scope, receive, send)
            if cookie and cookie != bearer and await self._state(cookie) is False:
                if not good:
                    return await self._ended(scope, receive, send)
                # signed in anew, only the browser still holds the old cookie: it counts for nothing
                name = _ACCESS_COOKIE.encode()
                scope["headers"] = [(k, b";".join(c for c in v.split(b";") if c.split(b"=")[0].strip() != name)
                                     if k == b"cookie" else v) for k, v in scope["headers"]]
        if getattr(scope["app"].state, "recipe_sync", False):
            await recipe_versions.sync_recent(db)
        await self.app(scope, receive, send)

    @staticmethod
    async def _state(token):
        """True — a live token, False — revoked, None — not a valid token (the handlers answer that)."""
        try:
            payload = _decode_token(token, SECRET_KEY, ALGORITHM)
        except Exception:
            return None
        return not await _is_revoked(db, payload)

    @staticmethod
    async def _ended(scope, receive, send):
        answer = _SAJSONResponse({"detail": "Сессия завершена — войдите снова"}, status_code=401)
        _clear_auth_cookies(answer)                 # or the old cookie would refuse the next sign-in as well
        await answer(scope, receive, send)


# F12: admin audit log middleware. Persists every mutating call to admin_router
# to `admin_audit_log` (append-only from the app's PoV — we never update or
# delete). Reads (GET) are ignored to keep the collection small. Response
# status is captured so we can distinguish successful actions from 403/500.
class AdminAuditLogMiddleware(Guard):
    def applies(self, scope):
        return scope["path"].startswith("/api/admin/") and scope["method"] not in ("GET", "HEAD", "OPTIONS")

    async def dispatch(self, request: Request, call_next):
        path = request.url.path or ""
        method = request.method
        # Only mutating admin calls are audited.
        if not path.startswith("/api/admin/") or method in ("GET", "HEAD", "OPTIONS"):
            return await call_next(request)
        response = await call_next(request)
        try:
            # Resolve who made the call, by the Bearer token or the session cookie (best-effort: a token that can't be
            # decoded must not fail the request).
            admin_id = None
            admin_email = None
            token = _extract_token(request)
            if token:
                try:
                    payload = _decode_access_token(token, SECRET_KEY, ALGORITHM)
                    admin_email = payload.get("sub")
                except Exception:
                    pass
            if admin_email:
                udoc = await _find_user_by_sub(db, admin_email, {"_id": 0, "id": 1, "is_admin": 1})
                if udoc:
                    admin_id = udoc.get("id")
                    if not udoc.get("is_admin"):
                        # Non-admin call to admin route — still worth logging.
                        pass

            client_ip = (
                request.headers.get("cf-connecting-ip")
                or (request.headers.get("x-forwarded-for", "").split(",")[0].strip() if request.headers.get("x-forwarded-for") else None)
                or (request.client.host if request.client else "unknown")
            )
            entry = {
                "path": path,
                "method": method,
                "status": getattr(response, "status_code", None),
                "admin_id": admin_id,
                "admin_email": admin_email,
                "ip": client_ip,
                "user_agent": (request.headers.get("user-agent", "") or "")[:200],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            # Fire-and-forget — never block the request on audit-log write.
            # Wrap in a guarded coroutine so a failing insert (e.g. Mongo down)
            # can't surface as an un-retrieved task exception in the event loop.
            async def _safe_audit_insert(_entry):
                try:
                    await db.admin_audit_log.insert_one(_entry)
                except Exception as _ie:
                    logger.warning(f"[audit] insert failed: {_ie}")
            asyncio.create_task(_safe_audit_insert(entry))
        except Exception as _e:
            # Audit-log failures must never break the actual request.
            logger.warning(f"[audit] failed to log admin call: {_e}")
        return response


# F13 (global soft-mode 2FA): enforce TOTP on every mutating call to
# admin_router. Soft-mode = only enforced when the admin has both
# `is_2fa_enabled=true` AND `two_factor_secret` set. If not, this is a no-op.
# GETs are exempt (viewing data doesn't need a fresh factor). Whitelist covers
# the auth flow itself so an admin can log in and set up 2FA before the gate
# becomes active.
_ADMIN_2FA_WHITELIST_PREFIXES = (
    "/api/auth/",  # login/logout/verify are on api_router, not admin_router
    "/api/security/2fa/",  # 2FA setup/verify endpoints
    "/api/security/passkey/",
    # Support-agent management is a low-risk admin task (adds/removes staff
    # accounts, no financial actions) — do not gate it behind TOTP so the
    # admin can manage the support team from the panel without a fresh 2FA
    # each time. Financial-scope endpoints (withdraw etc) keep the gate.
    "/api/admin/support/",
)

# Explicit exact-path exemptions for POST endpoints that are semantically
# READ-ONLY (they only accept a body because filter/id lists don't fit in a
# query string). Exports never mutate state, so gating them behind a fresh
# TOTP just breaks CSV download flows without adding security value.
_ADMIN_2FA_WHITELIST_EXACT_POSTS = (
    "/api/admin/transactions/export-csv",
    "/api/admin/telegram-bot-stats/export-csv",  # currently GET, kept for parity
)


class Admin2FAGateMiddleware(Guard):
    def applies(self, scope):
        return scope["path"].startswith("/api/admin/") and scope["method"] not in ("GET", "HEAD", "OPTIONS")

    async def dispatch(self, request: Request, call_next):
        path = request.url.path or ""
        method = request.method
        # Only mutating admin_router calls need the gate.
        if not path.startswith("/api/admin/") or method in ("GET", "HEAD", "OPTIONS"):
            return await call_next(request)
        # Whitelist bypass
        for prefix in _ADMIN_2FA_WHITELIST_PREFIXES:
            if path.startswith(prefix):
                return await call_next(request)
        if path in _ADMIN_2FA_WHITELIST_EXACT_POSTS:
            return await call_next(request)

        # Decode JWT (best-effort) — if there's no valid bearer token the
        # downstream Depends(get_current_user) will reject the request with a
        # proper 401 anyway; we shouldn't preempt that with a confusing error.
        # The same token the route itself will take (cookie first): otherwise any text in the header would hide the
        # admin's cookie from this gate.
        _tok = _extract_token(request)
        if not _tok:
            return await call_next(request)
        try:
            payload = _decode_access_token(_tok, SECRET_KEY, ALGORITHM)
        except Exception:
            return await call_next(request)  # bad token → let the route reject

        admin_email = payload.get("sub")
        if not admin_email:
            return await call_next(request)
        admin_doc = await _find_user_by_sub(
            db, admin_email, {"_id": 0, "is_admin": 1, "is_2fa_enabled": 1, "two_factor_secret": 1})
        # Soft-mode: only enforce when the account is admin AND has TOTP set up.
        if not admin_doc or not admin_doc.get("is_admin"):
            return await call_next(request)
        if not (admin_doc.get("is_2fa_enabled") and admin_doc.get("two_factor_secret")):
            # F13 hard-mode (opt-in): when ADMIN_2FA_REQUIRED=true, an admin WITHOUT
            # 2FA cannot perform mutating admin actions and is told to enable it first
            # (the enable-2FA endpoint is NOT under /api/admin/, so this never locks
            # them out). Default OFF so a fresh deploy can't accidentally brick admins.
            if os.environ.get("ADMIN_2FA_REQUIRED", "false").strip().lower() in ("1", "true", "yes"):
                return _SAJSONResponse(
                    status_code=403,
                    content={"detail": "Enable 2FA (TOTP) in your profile to perform admin actions."},
                )
            return await call_next(request)

        # TOTP required — verify header.
        totp_code = request.headers.get("X-Admin-TOTP") or request.headers.get("x-admin-totp")
        if not totp_code:
            return _SAJSONResponse(
                status_code=401,
                content={"detail": "TOTP required for this admin action"},
            )
        try:
            import pyotp as _pyotp
            from security.totp_crypto import decrypt_secret as _decrypt_totp
            _totp = _pyotp.TOTP(_decrypt_totp(admin_doc["two_factor_secret"]))
            if not _totp.verify(str(totp_code), valid_window=1):
                return _SAJSONResponse(
                    status_code=401,
                    content={"detail": "Invalid TOTP code"},
                )
        except Exception:
            return _SAJSONResponse(
                status_code=401,
                content={"detail": "Invalid TOTP code"},
            )
        return await call_next(request)


# ── F7: set httpOnly session cookie on successful auth responses ───────────
# Centralized so we don't have to edit ~12 token-issuing endpoints. Whenever a
# POST to /api/auth/* returns 200 with a top-level "token", we mirror it into an
# httpOnly `access_token` cookie (+ readable csrf_token). The JSON token stays
# for Bearer/mobile/Telegram fallback.

_AUTH_COOKIE_PATHS = (
    "/api/auth/login", "/api/auth/register", "/api/auth/register/verify",
    "/api/auth/login-verify-email", "/api/auth/login-2fa", "/api/auth/google",
    "/api/auth/google/callback", "/api/auth/telegram-link",
)


class AuthCookieMiddleware(Guard):
    def applies(self, scope):
        return scope["method"] == "POST" and scope["path"].startswith(_AUTH_COOKIE_PATHS)

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # Fast path: this middleware only touches successful auth POSTs. Do NOT
        # consume `response.body_iterator` on any other path — once the iterator
        # is drained the wrapping middlewares can't stream the body downstream
        # and Starlette raises `RuntimeError("No response returned.")`.
        path = request.url.path or ""
        should_intercept = (
            request.method == "POST"
            and getattr(response, "status_code", 0) == 200
            and any(path == p or path.startswith(p) for p in _AUTH_COOKIE_PATHS)
        )
        if not should_intercept:
            return response

        # From here on we MUST rebuild the response: `body_iterator` is about
        # to be consumed, so returning the original `response` would leave a
        # dead iterator behind (this was the source of the recurring
        # `RuntimeError: No response returned.` on 500s).
        try:
            body = b""
            async for chunk in response.body_iterator:
                body += chunk
        except Exception as _e:
            logger.warning(f"AuthCookieMiddleware: body drain failed for {path}: {_e}")
            # We can't recover a partially-drained iterator; hand back an
            # explicit 500 so the outer middlewares always see a real response
            # (never a "no response" situation).
            return _SAJSONResponse(status_code=500, content={"detail": "internal error"})

        new_resp = _StarletteResponse(
            content=body,
            status_code=response.status_code,
            media_type=response.media_type,
        )
        for k, v in response.headers.items():
            if k.lower() not in ("content-length",):
                new_resp.headers[k] = v
        try:
            data = json.loads(body)
            token = data.get("token") if isinstance(data, dict) else None
            if token and isinstance(token, str):
                _set_auth_cookies(new_resp, token)
        except Exception as _e:
            # Body isn't JSON or lacks `token` — that's fine, just don't set the cookie.
            logger.debug(f"AuthCookieMiddleware: token extraction skipped for {path}: {_e}")
        return new_resp


# ── F16: CSRF double-submit for cookie-authenticated mutating requests ─────
# Rule: mutating (POST/PUT/PATCH/DELETE) /api requests that authenticate via the
# httpOnly cookie AND carry no Authorization header must present a matching
# X-CSRF-Token header (== csrf_token cookie). Bearer-authenticated requests are
# skipped (a browser can't forge the Authorization header cross-site), as are
# the auth endpoints themselves (login/register set the cookie in the first place).
_CSRF_SAFE_METHODS = ("GET", "HEAD", "OPTIONS", "TRACE")
_CSRF_EXEMPT_PREFIXES = (
    "/api/auth/",       # login/register/logout bootstrap the session
    "/api/public/",
    "/api/telegram/",   # Telegram webhook (server-to-server)
    "/api/webhooks/",
)


class CSRFMiddleware(Guard):
    def applies(self, scope):
        return scope["method"].upper() not in _CSRF_SAFE_METHODS and scope["path"].startswith("/api/")

    async def dispatch(self, request: Request, call_next):
        method = request.method.upper()
        path = request.url.path or ""
        if method in _CSRF_SAFE_METHODS or not path.startswith("/api/"):
            return await call_next(request)
        for p in _CSRF_EXEMPT_PREFIXES:
            if path.startswith(p):
                return await call_next(request)
        # If a Bearer header is present, the request is not CSRF-able → allow.
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return await call_next(request)
        # Cookie-based auth path: require valid double-submit CSRF token.
        cookie_token = request.cookies.get("access_token")
        if cookie_token and cookie_token not in ("null", "undefined", ""):
            csrf_cookie = request.cookies.get(_CSRF_COOKIE)
            csrf_header = request.headers.get("X-CSRF-Token") or request.headers.get("x-csrf-token")
            if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
                return _SAJSONResponse(status_code=403, content={"detail": "CSRF token missing or invalid"})
        return await call_next(request)


# ── Outermost guard: swallow spurious "No response returned." on disconnect ──
# On Python 3.12 + anyio, a stack of BaseHTTPMiddleware can raise
# RuntimeError("No response returned.") when the client (or the CDN/proxy in
# front — e.g. Cloudflare) drops the connection mid-request. The client is
# already gone, so this is harmless, but it floods the logs with giant
# ExceptionGroup tracebacks and looks like the server is crashing. We swallow it
# ONLY when the request is genuinely disconnected; any other RuntimeError is
# re-raised so real bugs still surface as 500s. Registered LAST → outermost.
class ClientDisconnectGuardMiddleware:
    """Plain ASGI, so it costs nothing on a normal request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def _send(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, _send)
        except RuntimeError as exc:
            if str(exc) != "No response returned.":
                raise
            request = Request(scope, receive)
            try:
                disconnected = await request.is_disconnected()
            except Exception:
                disconnected = True
            if not disconnected:
                raise
            # DEBUG (not INFO): a benign, high-frequency event (closed tabs, mobile networks, Cloudflare timeouts)
            logger.debug("Client disconnected mid-request (suppressed 'No response returned')",
                         extra={"path": scope.get("path"), "method": scope.get("method")})
            if not started:
                await _StarletteResponse(status_code=204)(scope, receive, send)
