"""Linking a player's Telegram."""
import os
import uuid
from typing import Dict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends

from api.access import get_current_user
from api.base import db, logger
from api.catalog import get_user_filter, get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== TELEGRAM BINDING ====================

@api_router.post("/auth/link-telegram")
async def link_telegram(telegram_username: str, current_user: User = Depends(get_current_user)):
    """Link Telegram account for notifications"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    
    clean_username = telegram_username.strip().lstrip("@")
    if not clean_username:
        raise HTTPException(status_code=400, detail="Укажите username Telegram")
    
    await db.users.update_one(
        get_user_filter(ui["user"]),
        {"$set": {"telegram_username": clean_username, "telegram_notifications": True}}
    )
    
    return {"status": "linked", "telegram_username": clean_username}


@api_router.post("/auth/unlink-telegram")
async def unlink_telegram(current_user: User = Depends(get_current_user)):
    """Unlink Telegram account — clears ALL telegram-related fields so the UI
    doesn't show the account as still linked after a page refresh.

    Refuses if Telegram is the user's ONLY authentication method (no password,
    no wallet, no Google) — otherwise they'd lose access to their account.
    """
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")

    user_doc = ui["user"]
    has_password = bool(user_doc.get("hashed_password"))
    has_wallet = bool(user_doc.get("wallet_address") or user_doc.get("raw_address"))
    has_google = bool(user_doc.get("google_id")) or user_doc.get("registration_method") == "google"
    if not (has_password or has_wallet or has_google):
        raise HTTPException(
            status_code=400,
            detail="telegram_only_auth_cannot_unlink",
        )

    # Remember the chat_id so we can send a "Telegram unlinked" notification
    # AFTER the DB write, before returning.
    _chat_id = str(user_doc.get("telegram_chat_id") or user_doc.get("telegram_id") or "").strip()

    await db.users.update_one(
        get_user_filter(ui["user"]),
        {"$unset": {
            "telegram_id": "",
            "telegram_user_id": "",
            "telegram_chat_id": "",
            "telegram_username": "",
            "telegram_verified": "",
            "telegram_notifications": "",
        }}
    )

    try:
        if _chat_id:
            from routes.telegram_notifications import notify_link_event as _notify_link_event
            import asyncio as _asyncio
            _asyncio.create_task(_notify_link_event(db, _chat_id, "unlinked"))
    except Exception:
        pass

    return {"status": "unlinked"}


# ==================== TELEGRAM INTEGRATION ====================

# Store for telegram linking tokens (in production use Redis)
telegram_link_tokens: Dict[str, Dict] = {}

@api_router.post("/telegram/generate-link-token")
async def generate_telegram_link_token(current_user: User = Depends(get_current_user)):
    """Generate a unique token for linking Telegram via Deep Link"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    
    # Generate unique token
    link_token = str(uuid.uuid4())[:16].replace("-", "").upper()

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=10)
    token_doc = {
        "user_id": ui["user"].get("id"),
        "user_filter": get_user_filter(ui["user"]),
        "created_at": now,
        "expires_at": expires_at,
    }

    # Store token BOTH in memory (fast path for same-process /start) AND in MongoDB
    # (survives supervisor/systemd restart between "generate link" click on the
    # website and the user actually opening the link in Telegram — that gap is
    # 10 minutes and prod backends restart on deploy far more often than that,
    # which is why linking silently failed previously).
    telegram_link_tokens[link_token] = token_doc
    try:
        await db.telegram_link_tokens.update_one(
            {"_id": link_token},
            {"$set": {**token_doc, "_id": link_token}},
            upsert=True,
        )
        # Best-effort TTL cleanup — sweep expired docs so the collection stays small.
        await db.telegram_link_tokens.delete_many({"expires_at": {"$lt": now}})
    except Exception as _e:
        logger.warning(f"telegram_link_tokens persist failed (falling back to memory): {_e}")

    # Clean up expired tokens in memory too
    expired = [k for k, v in telegram_link_tokens.items() if v["expires_at"] < now]
    for k in expired:
        del telegram_link_tokens[k]
    
    # Get bot username from env or admin settings
    bot_username = os.environ.get("TELEGRAM_BOT_USERNAME", "")
    if not bot_username:
        bot_settings = await db.admin_settings.find_one({"type": "telegram_bot"}, {"_id": 0})
        bot_username = bot_settings.get("bot_username", "sale2x_bot") if bot_settings else "sale2x_bot"
    
    return {
        "token": link_token,
        "expires_in": 600,  # 10 minutes
        "bot_link": f"https://telegram.me/{bot_username}?start={link_token}"
    }

# (REMOVED) POST /api/telegram/link-callback — it took telegram_id / telegram_username from the CALLER with no
# Telegram signature, so a player could bind any Telegram id to his account. Linking is done by the bot itself
# (telegram_bot.py checks the link token in-process) and by the signed Telegram login flows.


@api_router.get("/telegram/check-link")
async def check_telegram_link(current_user: User = Depends(get_current_user)):
    """Check if user has linked Telegram"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    
    user = ui["user"]
    return {
        "is_linked": bool(user.get("telegram_chat_id")),
        "telegram_id": user.get("telegram_chat_id"),
        "telegram_username": user.get("telegram_username")
    }

@api_router.post("/user/link-telegram")
async def link_telegram(chat_id: str, current_user: User = Depends(get_current_user)):  # noqa: F811
    """Link Telegram chat_id to user account for notifications"""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="User not found")
    
    await db.users.update_one(
        get_user_filter(ui["user"]),
        {"$set": {"telegram_chat_id": chat_id}}
    )
    
    return {"status": "linked", "chat_id": chat_id}

@api_router.delete("/user/unlink-telegram")
async def unlink_telegram(current_user: User = Depends(get_current_user)):  # noqa: F811
    """Unlink Telegram from user account — clears ALL telegram-related fields."""
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        raise HTTPException(status_code=401, detail="User not found")
    
    await db.users.update_one(
        get_user_filter(ui["user"]),
        {"$unset": {
            "telegram_id": "",
            "telegram_chat_id": "",
            "telegram_username": "",
            "telegram_notifications": "",
        }}
    )
    
    return {"status": "unlinked"}
