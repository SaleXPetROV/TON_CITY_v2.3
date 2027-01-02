"""Telegram webhook: registration, diagnostics, passing updates to the bot process."""
import os
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Depends
from pydantic import BaseModel

from security_middleware import limiter
from telegram_bot import get_telegram_bot
from api.access import get_current_admin_with_2fa
from api.base import db, logger
from api.models import User
from core import bot_token as bot_token_store

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


# ==================== TELEGRAM BOT WEBHOOK ====================

# Base URL for the Telegram Bot API (override via TELEGRAM_API_BASE env to route
# through a proxy / Cloudflare Worker on Telegram-blocked servers).
TELEGRAM_API_BASE = os.environ.get(
    "TELEGRAM_API_BASE", "https://api.telegram.org"
).rstrip("/")

class TelegramUpdate(BaseModel):
    update_id: int = 0
    message: dict = None
    callback_query: dict = None


def _detect_backend_url(request: Optional[Request] = None) -> str:
    """Detect the publicly-reachable backend URL. Priority: BACKEND_URL env →
    PUBLIC_APP_URL env → X-Forwarded headers → REACT_APP_BACKEND_URL from
    frontend/.env. Returns '' if none can be determined.
    """
    backend_url = (
        os.environ.get("BACKEND_URL", "").strip()
        or os.environ.get("PUBLIC_APP_URL", "").strip()
    )
    if not backend_url and request is not None:
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
        if host:
            backend_url = f"{scheme}://{host}"
    if not backend_url:
        for env_path in ("/var/www/gramcity/frontend/.env", "/app/frontend/.env"):
            try:
                if os.path.exists(env_path):
                    with open(env_path, "r") as f:
                        for line in f:
                            if line.startswith("REACT_APP_BACKEND_URL="):
                                backend_url = line.split("=", 1)[1].strip().strip('"').strip("'")
                                break
                    if backend_url:
                        break
            except Exception:
                pass
    return backend_url.rstrip("/") if backend_url else ""


def _proxy_hint() -> str:
    """Warn when TELEGRAM_PROXY_URL is set to something that is NOT a real
    forward proxy (the #1 cause of '400 Bad Request, url=...workers.dev' — every
    Telegram API call is routed through it and fails)."""
    try:
        p = os.environ.get("TELEGRAM_PROXY_URL", "").strip().lower()
        if not p:
            return ""
        if "workers.dev" in p or not p.startswith(("http://", "https://", "socks4://", "socks5://")):
            return (
                " — ПОДСКАЗКА: TELEGRAM_PROXY_URL указывает на НЕ-прокси "
                f"({p}). Все запросы к api.telegram.org идут через него и падают. "
                "Cloudflare Worker (*.workers.dev) прокси не является. Удалите "
                "TELEGRAM_PROXY_URL из backend/.env (сервер обычно достаёт "
                "Telegram напрямую) и перезапустите backend."
            )
    except Exception:
        pass
    return ""


def _webhook_url_hint(webhook_url: str) -> str:
    """Return an actionable hint when the webhook URL looks misconfigured.
    The #1 real-world failure is a STALE `TELEGRAM_WEBHOOK_URL` env pointing at an
    old proxy (e.g. a *.workers.dev Cloudflare Worker that no longer exists), which
    Telegram rejects with a generic 400 Bad Request."""
    try:
        u = (webhook_url or "").lower()
        env_override = os.environ.get("TELEGRAM_WEBHOOK_URL", "").strip()
        backend_url = _detect_backend_url()
        expected = f"{backend_url}/api/telegram/webhook" if backend_url else ""
        if env_override and ("workers.dev" in u or (backend_url and not u.startswith(backend_url.lower()))):
            msg = (
                " — ПОДСКАЗКА: webhook берётся из переменной окружения "
                "TELEGRAM_WEBHOOK_URL и указывает на посторонний/устаревший адрес. "
                "Удалите TELEGRAM_WEBHOOK_URL из backend/.env (тогда адрес соберётся "
                "автоматически)"
            )
            if expected:
                msg += f", либо задайте TELEGRAM_WEBHOOK_URL={expected}"
            return msg + ", и перезапустите backend."
        if not u.startswith("https://"):
            return " — ПОДСКАЗКА: Telegram требует HTTPS-URL для webhook."
    except Exception:
        pass
    return ""


async def _register_telegram_webhook(bot_token: str, request: Optional[Request] = None) -> dict:
    """Register (or re-register) the Telegram webhook with a fresh secret_token.

    Persists bot_token + webhook_url + webhook_secret_token in
    game_settings.telegram_settings. Returns {ok, url, error?}.
    """
    import aiohttp as _aiohttp
    import secrets as _secrets

    # TELEGRAM_WEBHOOK_URL (env) overrides domain auto-detection. This lets ops
    # point Telegram's webhook at a proxy (e.g. a Cloudflare Worker) instead of
    # the server's own — possibly network-blocked — domain. When unset we fall
    # back to deriving it from the detected backend URL.
    webhook_url = os.environ.get("TELEGRAM_WEBHOOK_URL", "").strip()
    # Guard against copy-paste junk in .env (trailing '>', quotes, angle brackets,
    # whitespace) that would make Telegram reject the URL with a generic 400.
    webhook_url = webhook_url.strip().strip("<>").strip().strip('"').strip("'").strip()
    if not webhook_url:
        backend_url = _detect_backend_url(request)
        if not backend_url:
            return {"ok": False, "error": (
                "BACKEND_URL не определён. Пропишите PUBLIC_APP_URL или "
                "TELEGRAM_WEBHOOK_URL в backend/.env или откройте админку по "
                "публичному домену."
            )}
        webhook_url = f"{backend_url}/api/telegram/webhook"
    secret_token = _secrets.token_urlsafe(32)

    # Optional outbound proxy for servers where Telegram is network-blocked.
    # NOTE: this MUST be a real HTTP/SOCKS forward proxy. A Cloudflare Worker
    # (*.workers.dev) is NOT a proxy and will make EVERY Telegram call fail with
    # "400 Bad Request, url=<worker>". _proxy_hint() surfaces this clearly.
    _tg_proxy = os.environ.get("TELEGRAM_PROXY_URL", "").strip() or None

    async with _aiohttp.ClientSession(trust_env=True) as session:
        try:
            await session.post(
                f"{TELEGRAM_API_BASE}/bot{bot_token}/deleteWebhook",
                timeout=_aiohttp.ClientTimeout(total=15),
                proxy=_tg_proxy,
            )
        except Exception:
            pass
        try:
            res = await session.post(
                f"{TELEGRAM_API_BASE}/bot{bot_token}/setWebhook",
                json={"url": webhook_url, "secret_token": secret_token},
                timeout=_aiohttp.ClientTimeout(total=25),
                proxy=_tg_proxy,
            )
            data = await res.json()
        except TimeoutError:
            return {"ok": False, "error": (
                "не удалось подключиться к api.telegram.org (таймаут). "
                "Сервер не может достучаться до Telegram — проверьте сетевой "
                "доступ/файрвол или задайте TELEGRAM_PROXY_URL в backend/.env."
            )}
        except Exception as e:
            detail = str(e) or type(e).__name__
            return {"ok": False, "error": f"Telegram API error: {detail}{_proxy_hint()}{_webhook_url_hint(webhook_url)}"}

    if not data.get("ok"):
        desc = data.get("description", "Unknown error")
        return {"ok": False, "error": f"{desc} (webhook_url={webhook_url}){_proxy_hint()}{_webhook_url_hint(webhook_url)}"}

    await db.game_settings.update_one(
        {"type": "telegram_settings"},
        {"$set": {
            "type": "telegram_settings",
            "bot_token": bot_token,
            "webhook_url": webhook_url,
            "webhook_secret_token": secret_token,
        }},
        upsert=True,
    )
    await bot_token_store.changed(db)
    await _notify_bot_reload_token()
    return {"ok": True, "url": webhook_url}


# ── Independent bot process (bot_webhook_server.py) ──
# server.py acts ONLY as a mailbox: it receives the Telegram webhook, verifies
# it, and forwards the raw update to a SEPARATE OS process that runs all bot
# logic. Because the two processes have independent event loops and sockets,
# heavy game-API traffic can never delay/interrupt bot button handling (and
# vice-versa). Endpoint + timeout are overridable via env for other setups.
BOT_INTERNAL_URL = os.environ.get(
    "BOT_INTERNAL_URL", "http://127.0.0.1:8002/internal/telegram/update"
)
# Endpoint on the bot process to force a token reload after an admin token change.
BOT_RELOAD_TOKEN_URL = os.environ.get(
    "BOT_RELOAD_TOKEN_URL", "http://127.0.0.1:8002/internal/reload-token"
)
_bot_forward_client = None


def _get_bot_forward_client():
    """Lazily-created shared httpx client for forwarding updates to the bot
    process (reused across requests to avoid per-update socket churn at scale)."""
    global _bot_forward_client
    if _bot_forward_client is None:
        import httpx
        _bot_forward_client = httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.0))
    return _bot_forward_client


async def _notify_bot_reload_token():
    """Tell the independent bot process to drop its cached token and re-read the
    DB. Called after the admin saves/changes the bot token so /start replies
    from the NEW bot immediately (fire-and-forget, never blocks the response)."""
    try:
        client = _get_bot_forward_client()
        await client.post(BOT_RELOAD_TOKEN_URL)
    except Exception as e:
        logger.warning(f"Failed to notify bot process to reload token: {e}")


async def _forward_update_to_bot(update: dict):
    """Process a raw Telegram update.

    Runs in a BackgroundTask so it never blocks the webhook 200 OK to Telegram.
    Prefers the in-process bot (no external bot_webhook_server needed); falls
    back to BOT_INTERNAL_URL if it is reachable.
    """
    # Preferred path: process in-process.
    try:
        bot = get_telegram_bot()
    except Exception:
        bot = None
    if bot is not None:
        try:
            await bot.process_webhook(update)
            return
        except Exception as e:
            logger.warning(f"in-process bot update failed: {e}")
    # Fallback: independent bot_webhook_server.
    try:
        client = _get_bot_forward_client()
        await client.post(BOT_INTERNAL_URL, json=update)
    except Exception as e:
        logger.warning(f"Failed to forward Telegram update to bot process: {e}")


@api_router.post("/telegram/webhook")
@limiter.limit("120/minute")
async def telegram_webhook(request: Request, background_tasks: BackgroundTasks):
    """Telegram webhook — MAILBOX ONLY.

    F34: verify X-Telegram-Bot-Api-Secret-Token header against the secret we
    passed to Telegram at setWebhook time. If we have a stored secret_token
    but the incoming header doesn't match, drop silently.
    F36: rate-limited to 120 req/min per IP.

    This endpoint does NOT process bot logic. It verifies the request, grabs
    the JSON, and forwards it to the independent `bot_webhook_server.py` process
    (see BOT_INTERNAL_URL), then returns 200 OK to Telegram in ~1-2 ms.
    """
    try:
        settings = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0})
        expected_secret = (settings or {}).get("webhook_secret_token")
        if expected_secret:
            incoming = request.headers.get("x-telegram-bot-api-secret-token", "")
            import hmac as _hmac
            if not incoming or not _hmac.compare_digest(incoming, expected_secret):
                logger.warning("Telegram webhook: secret_token mismatch (dropped)")
                return {"ok": True}
    except Exception as _e:
        logger.warning(f"Telegram webhook secret verification error: {_e}")

    try:
        update = await request.json()
    except Exception as e:
        logger.warning(f"Telegram webhook: bad JSON body: {e}")
        return {"ok": True}

    # Hand the update to the independent bot process and ack Telegram instantly.
    background_tasks.add_task(_forward_update_to_bot, update)
    return {"ok": True}


@api_router.get("/telegram/webhook")
async def telegram_webhook_diagnostics():
    """Public diagnostic endpoint — helps debug 'bot doesn't reply on /start'.
    Safe to expose: returns only booleans and Telegram's own webhook status
    (no secrets). Anyone can query it, but nothing sensitive leaks.
    """
    diag = {
        "endpoint_reachable": True,
        "bot_token_loaded": False,
        "bot_initialized": False,
        "webhook_from_telegram": None,
    }
    try:
        bot = get_telegram_bot()
        diag["bot_initialized"] = bool(bot)
        if bot:
            tok = await bot.get_bot_token()
            diag["bot_token_loaded"] = bool(tok)
            if tok:
                import aiohttp as _aio
                async with _aio.ClientSession() as _s:
                    r = await _s.get(
                        f"{TELEGRAM_API_BASE}/bot{tok}/getWebhookInfo",
                        timeout=_aio.ClientTimeout(total=5),
                    )
                    if r.status == 200:
                        j = await r.json()
                        diag["webhook_from_telegram"] = j.get("result")
    except Exception as e:
        diag["error"] = str(e)[:200]
    return diag


@admin_router.post("/telegram/set-webhook")
async def admin_set_telegram_webhook(bot_token: str, request: Request, admin: User = Depends(get_current_admin_with_2fa)):
    """Set Telegram bot webhook.

    F34: uses shared _register_telegram_webhook() which rotates a fresh
    secret_token on every call.
    """
    result = await _register_telegram_webhook(bot_token, request)
    if result.get("ok"):
        return {"status": "webhook_set", "url": result["url"]}
    raise HTTPException(status_code=400, detail=f"Ошибка: {result.get('error', 'Unknown')}")
