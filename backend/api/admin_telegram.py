"""Admin: the Telegram bot — token, links, channel, statistics."""
import os
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel

from telegram_bot import init_telegram_bot
from api.access import get_admin_user, get_current_admin_with_2fa
from api.base import db, logger
from api.bot_webhook import _notify_bot_reload_token, _register_telegram_webhook
from api.models import User
from core import bot_token as bot_token_store

admin_router = APIRouter(prefix="/api/admin")


@admin_router.get("/telegram-bot-stats")
async def admin_telegram_bot_stats(admin: User = Depends(get_admin_user)):
    """Statistics for Telegram bot users.

    Returns:
      • total, premium_count, non_premium_count — aggregate counters over
        all `telegram_mappings` (i.e. everyone who has interacted with the bot).
      • users — per-bot-user detail: telegram username, is_premium,
        first_activity_at, last_activity_at, bot language, and — if the bot
        chat has been linked to a project account via /link (or the deep-link
        flow) — the corresponding project username/email.
    """
    mappings = await db.telegram_mappings.find({}, {"_id": 0}).sort("last_activity_at", -1).to_list(5000)

    chat_ids = [m.get("chat_id") for m in mappings if m.get("chat_id")]
    linked_users = {}
    if chat_ids:
        async for u in db.users.find(
            {"$or": [
                {"telegram_chat_id": {"$in": chat_ids}},
                {"telegram_id": {"$in": chat_ids}},
            ]},
            {"_id": 0, "id": 1, "username": 1, "email": 1, "display_name": 1,
             "telegram_chat_id": 1, "telegram_id": 1},
        ):
            key = u.get("telegram_chat_id") or u.get("telegram_id")
            if key:
                linked_users[str(key)] = u

    total = len(mappings)
    premium_count = sum(1 for m in mappings if m.get("is_premium"))
    non_premium_count = total - premium_count

    users_out = []
    for m in mappings:
        cid = str(m.get("chat_id") or "")
        linked = linked_users.get(cid)
        users_out.append({
            "chat_id": cid,
            "telegram_user_id": m.get("telegram_user_id") or "",
            "username": m.get("username") or "",
            "first_name": m.get("first_name") or "",
            "is_premium": bool(m.get("is_premium", False)),
            "language": m.get("language") or m.get("tg_language_code") or "",
            # Return raw values only — no silent fallback to updated_at, which
            # would make "first activity" tick forward on every bot ping and
            # always look identical to "last activity". A missing value means
            # the row predates the migration and hasn't had a new hit yet.
            "first_activity_at": m.get("first_activity_at") or "",
            "last_activity_at": m.get("last_activity_at") or m.get("updated_at") or "",
            "linked_account": ({
                "id": linked.get("id"),
                "username": linked.get("username"),
                "email": linked.get("email"),
                "display_name": linked.get("display_name"),
            } if linked else None),
        })

    return {
        "total": total,
        "premium_count": premium_count,
        "non_premium_count": non_premium_count,
        "users": users_out,
    }


@admin_router.get("/telegram-bot-stats/export-csv")
async def admin_telegram_bot_stats_export(admin: User = Depends(get_admin_user)):
    """CSV export of the Telegram-bot user statistics table.

    One column per field — opens correctly in Excel/Numbers/Google Sheets
    regardless of the machine's list separator (we emit UTF-8 BOM + a
    `sep=,` hint on the first line for Russian/German Excel locales).
    """
    from fastapi.responses import StreamingResponse
    import csv
    import io

    data = await admin_telegram_bot_stats(admin=admin)
    users = data.get("users", [])

    output = io.StringIO()
    output.write("\ufeff")          # UTF-8 BOM for Excel
    output.write("sep=,\r\n")       # Excel delimiter hint
    writer = csv.writer(output, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow([
        "Chat ID", "Telegram User ID", "Username", "First Name",
        "Is Premium", "Bot Language", "First Activity", "Last Activity",
        "Linked Project ID", "Linked Username", "Linked Email", "Linked Display Name",
    ])
    for u in users:
        linked = u.get("linked_account") or {}
        writer.writerow([
            u.get("chat_id", "") or "",
            u.get("telegram_user_id", "") or "",
            u.get("username", "") or "",
            u.get("first_name", "") or "",
            "Yes" if u.get("is_premium") else "No",
            u.get("language", "") or "",
            u.get("first_activity_at", "") or "",
            u.get("last_activity_at", "") or "",
            linked.get("id", "") or "",
            linked.get("username", "") or "",
            linked.get("email", "") or "",
            linked.get("display_name", "") or "",
        ])

    output.seek(0)
    filename = f"telegram_bot_users_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Cache-Control": "no-store",
        },
    )

@admin_router.get("/telegram/check")
async def admin_telegram_check(admin: User = Depends(get_admin_user)):
    """«Проверить связь с Telegram»: every route to the Bot API (TELEGRAM_API_BASE, fallbacks, api.telegram.org, with
    and without the server-wide proxy) — which one works; the working one becomes the route of this process."""
    from telegram_bot import get_telegram_bot, init_telegram_bot, TelegramBot
    bot = get_telegram_bot() or await init_telegram_bot(db)
    if not bot:
        return {"ok": False, "text": "бот не запущен", "probes": []}
    d = await bot.diagnose()
    return {"ok": d["ok"], "text": TelegramBot.explain(d), "base_host": d.get("base_host"),
            "probes": [{k: p[k] for k in ("host", "ok", "status", "error", "ms", "env_proxy", "proxy")} for p in d["probes"]]}


@admin_router.get("/settings/telegram-bot")
async def get_telegram_bot_config(admin: User = Depends(get_admin_user)):
    """Get telegram bot configuration"""
    settings = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0})
    admin_settings = await db.admin_settings.find_one({"type": "telegram_bot"}, {"_id": 0})
    from core.miniapp_links import app_base
    
    return {
        # False — the bot has no Mini App at all: its buttons open the website until the link below is set
        "miniapp_ready": bool(await app_base(db)),
        "bot_configured": bool(settings and settings.get("bot_token")),
        "webhook_url": settings.get("webhook_url") if settings else None,
        "admin_telegram_id": admin_settings.get("admin_telegram_id") if admin_settings else None,
        "bot_username": admin_settings.get("bot_username") if admin_settings else None,
        "channel_id": (admin_settings.get("channel_id") if admin_settings else None) or "",
        # Block 1: URL used as the "Open app" button under every Telegram
        # notification (low-resource alerts, etc.). Admin-configurable.
        "app_url": (settings.get("app_url") if settings else None) or "",
        # Mini App link the referral links are built from (t.me/<bot>/<app>); empty → t.me/<bot>?startapp=…
        "miniapp_link": (settings.get("miniapp_link") if settings else None) or "",
    }


class TelegramMiniAppLinkRequest(BaseModel):
    miniapp_link: str


@admin_router.post("/settings/telegram-miniapp-link")
async def set_telegram_miniapp_link(data: TelegramMiniAppLinkRequest, admin: User = Depends(get_admin_user)):
    """The Telegram Mini App link referral links open (https://t.me/<bot>/<app>). Empty = the bot's Main Mini App."""
    from core.miniapp_links import app_base, invalidate as invalidate_app
    from core.ref_links import _norm_tme, miniapp_base, invalidate
    raw = (data.miniapp_link or "").strip()
    url = _norm_tme(raw) if raw else ""
    if raw and not url:
        raise HTTPException(status_code=400, detail="Ссылка должна быть вида https://t.me/<бот>/<приложение>")
    await db.game_settings.update_one(
        {"type": "telegram_settings"},
        {"$set": {"type": "telegram_settings", "miniapp_link": url}},
        upsert=True,
    )
    invalidate()
    invalidate_app()
    base = await miniapp_base(db)
    return {"status": "ok", "miniapp_link": url, "miniapp_ready": bool(await app_base(db)), "example": f"{base}{'&' if '?' in base else '?'}startapp=<id игрока>" if base else ""}


class TelegramAppUrlRequest(BaseModel):
    app_url: str


@admin_router.post("/settings/telegram-app-url")
async def set_telegram_app_url(data: TelegramAppUrlRequest, admin: User = Depends(get_admin_user)):
    """Update the URL behind the «Open app» inline button used in Telegram
    notifications. Must be an http(s) URL — basic validation only."""
    url = (data.app_url or "").strip()
    if url and not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="URL должен начинаться с http:// или https://")
    await db.game_settings.update_one(
        {"type": "telegram_settings"},
        {"$set": {"type": "telegram_settings", "app_url": url}},
        upsert=True,
    )
    return {"status": "ok", "app_url": url}

@admin_router.post("/settings/telegram-admin-id")
async def set_telegram_admin_id(admin: User = Depends(get_admin_user), admin_telegram_id: str = ""):
    """Set admin telegram ID for notifications"""
    if not admin_telegram_id:
        raise HTTPException(status_code=400, detail="Telegram ID обязателен")
    
    await db.admin_settings.update_one(
        {"type": "telegram_bot"},
        {"$set": {
            "type": "telegram_bot",
            "admin_telegram_id": admin_telegram_id.strip(),
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    
    return {"status": "success", "admin_telegram_id": admin_telegram_id}

@admin_router.post("/settings/telegram-webhook")
async def setup_telegram_webhook_admin(request: Request, admin: User = Depends(get_current_admin_with_2fa)):
    """Setup telegram webhook using current backend URL.

    F34: routed through the shared _register_telegram_webhook() helper so the
    secret_token is rotated on every re-run. Requires a bot_token to already
    be saved (from either save_telegram_settings or admin_set_telegram_webhook).
    """
    settings = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0})
    bot_token = (settings or {}).get("bot_token")
    if not bot_token:
        alt = await db.admin_settings.find_one({"type": "telegram_bot"}, {"_id": 0})
        bot_token = (alt or {}).get("bot_token")
    if not bot_token:
        bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not bot_token:
        raise HTTPException(status_code=400, detail="Bot token не настроен")

    result = await _register_telegram_webhook(bot_token, request)
    if result.get("ok"):
        return {"status": "success", "webhook_url": result["url"]}
    raise HTTPException(status_code=500, detail=result.get("error", "Unknown error"))

class TelegramBotTokenRequest(BaseModel):
    bot_token: str


@admin_router.post("/settings/telegram-bot-token")
async def set_telegram_bot_token(data: TelegramBotTokenRequest, admin: User = Depends(get_admin_user)):
    """Persist the Telegram bot token WITHOUT registering a webhook.

    Fix for 'нажимаю сохранить — ничего не происходит': previously the only
    way to save a token was via set-webhook, which fails (and drops the token)
    whenever Telegram can't reach the webhook URL. Saving the token and
    activating the webhook are now two independent steps.
    """
    bot_token = (data.bot_token or "").strip()
    if not bot_token or ":" not in bot_token:
        raise HTTPException(status_code=400, detail="Некорректный токен бота")

    now = datetime.now(timezone.utc).isoformat()
    # Canonical location used by the bot runtime + webhook helper.
    await db.game_settings.update_one(
        {"type": "telegram_settings"},
        {"$set": {"type": "telegram_settings", "bot_token": bot_token, "updated_at": now}},
        upsert=True,
    )
    # Mirror into admin_settings (used by other admin reads).
    await db.admin_settings.update_one(
        {"type": "telegram_bot"},
        {"$set": {"type": "telegram_bot", "bot_token": bot_token, "updated_at": now}},
        upsert=True,
    )
    await bot_token_store.changed(db)
    # Re-init the in-process bot so notifications work immediately.
    try:
        await init_telegram_bot(db)
    except Exception as e:
        logger.warning(f"telegram bot re-init after token save failed: {e}")
    # Tell the independent bot process to pick up the new token right away.
    await _notify_bot_reload_token()
    return {"status": "success", "bot_configured": True}


class TelegramChannelRequest(BaseModel):
    channel_id: str


@admin_router.post("/settings/telegram-channel")
async def set_telegram_channel(data: TelegramChannelRequest, admin: User = Depends(get_admin_user)):
    """Persist the Telegram CHANNEL that published announcements are mirrored to.

    Accepts a public channel @username (with or without the leading @) or a
    numeric channel id like -1001234567890. The bot must be an ADMIN of that
    channel to be able to post. Announcements published via the admin panel are
    then posted into this channel, formatted exactly like the bot's messages.
    """
    raw = (data.channel_id or "").strip()
    channel_id = ""
    if raw:
        if raw.lstrip("-").isdigit():
            channel_id = raw                       # numeric id, e.g. -1001234567890
        else:
            channel_id = "@" + raw.lstrip("@")     # public @username
    await db.admin_settings.update_one(
        {"type": "telegram_bot"},
        {"$set": {
            "type": "telegram_bot",
            "channel_id": channel_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
        upsert=True,
    )
    return {"status": "success", "channel_id": channel_id}


@admin_router.post("/settings/telegram-bot-username")
async def set_telegram_bot_username(data: dict, admin: User = Depends(get_admin_user)):
    """Set telegram bot username for public display"""
    username = data.get("username", "").strip().replace("@", "")
    if not username:
        raise HTTPException(status_code=400, detail="Username обязателен")
    
    await db.admin_settings.update_one(
        {"type": "telegram_bot"},
        {"$set": {
            "bot_username": username,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    
    return {"status": "success", "bot_username": username}

# Telegram Admin Settings
class TelegramBotSettings(BaseModel):
    bot_username: str
    bot_token: Optional[str] = None
    admin_telegram_id: str

@admin_router.get("/telegram-settings")
async def get_telegram_settings(admin: User = Depends(get_admin_user)):
    """Get Telegram bot settings"""
    settings = await db.admin_settings.find_one({"type": "telegram_bot"}, {"_id": 0})
    if not settings:
        return {
            "bot_username": os.environ.get("TELEGRAM_BOT_USERNAME", "sale2x_bot"),
            "admin_telegram_id": os.environ.get("TELEGRAM_ADMIN_ID", ""),
            "has_bot_token": bool(os.environ.get("TELEGRAM_BOT_TOKEN"))
        }
    return {
        "bot_username": settings.get("bot_username", ""),
        "admin_telegram_id": settings.get("admin_telegram_id", ""),
        "has_bot_token": bool(settings.get("bot_token"))
    }

@admin_router.post("/telegram-settings")
async def save_telegram_settings(data: TelegramBotSettings, request: Request, admin: User = Depends(get_current_admin_with_2fa)):
    """Save Telegram bot settings.

    Fix for 'bot doesn't work on server after entering token via admin panel':
    when a new `bot_token` is provided, we now automatically register the
    webhook with Telegram (with a fresh secret_token, F34). Previously this
    endpoint only persisted the token to admin_settings and never called
    Telegram's setWebhook — so the bot would appear silent to the user until
    they discovered the separate 'Set Webhook' button in AdminPage.
    """
    update_data = {
        "type": "telegram_bot",
        "bot_username": data.bot_username.lstrip("@"),
        "admin_telegram_id": data.admin_telegram_id,
        "updated_at": datetime.now(timezone.utc).isoformat()
    }

    if data.bot_token:
        update_data["bot_token"] = data.bot_token

    await db.admin_settings.update_one(
        {"type": "telegram_bot"},
        {"$set": update_data},
        upsert=True
    )
    try:
        await bot_token_store.changed(db)            # referral links use the bot username, in every process
    except Exception:
        pass

    response = {"status": "success"}

    # When the admin supplies a bot token here, mirror the token into the
    # canonical `game_settings.telegram_settings` doc AND register the webhook.
    if data.bot_token:
        # Mirror into the canonical game_settings doc up-front so the bot uses
        # the NEW token even if webhook registration below fails (get_bot_token
        # reads game_settings first). Then notify the bot process to reload.
        await db.game_settings.update_one(
            {"type": "telegram_settings"},
            {"$set": {"type": "telegram_settings", "bot_token": data.bot_token,
                      "updated_at": datetime.now(timezone.utc).isoformat()}},
            upsert=True,
        )
        await bot_token_store.changed(db)
        await _notify_bot_reload_token()
        try:
            reg = await _register_telegram_webhook(data.bot_token, request)
            if reg.get("ok"):
                response["webhook_set"] = True
                response["webhook_url"] = reg["url"]
            else:
                response["webhook_set"] = False
                response["webhook_error"] = reg.get("error", "unknown")
                logger.warning(f"Auto-setup webhook failed via /admin/telegram-settings: {reg.get('error')}")
        except Exception as e:
            response["webhook_set"] = False
            response["webhook_error"] = str(e)
            logger.warning(f"Auto-setup webhook exception via /admin/telegram-settings: {e}")

    return response
