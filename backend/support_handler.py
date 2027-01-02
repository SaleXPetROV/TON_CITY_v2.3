"""
GRAM City — Support System
=========================
Полнофункциональная система поддержки с:
- REST API для пользователей, агентов и админа
- WebSocket для real-time чата
- Скрытый обфусцированный URL для агентов/админа
- Антифрод (rate-limit, лог просмотра конф. данных, защита от race-claim)
- Загрузка изображений локально
- Уведомления через Telegram-бот (если WebApp закрыт)
"""
from fastapi import APIRouter, HTTPException, Depends, WebSocket, WebSocketDisconnect, UploadFile, File, Form, Request
from fastapi.security import HTTPBearer
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone, timedelta
import uuid
import os
import json
import asyncio
import logging
import shutil
import time
import secrets
from pathlib import Path

from passlib.context import CryptContext

logger = logging.getLogger(__name__)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Routers
support_router = APIRouter(prefix="/api/support", tags=["Support"])
support_agent_router = APIRouter(prefix="/api/sys-ops", tags=["SupportAgent"])
support_admin_router = APIRouter(prefix="/api/admin/support", tags=["SupportAdmin"])
from auth_cookie import CookieOrBearer
from core import bus, presence
from core.helpers import nz_or
from core.websocket import send_to_all
security = CookieOrBearer(auto_error=False)

# Globals (set from server.py)
db = None
_get_current_user = None
_get_admin_user = None
_telegram_bot_getter = None  # callable returning bot instance


# Dependency wrappers — FastAPI evaluates these at request time, so we forward
# to the module-level callables configured via init_support().
async def get_current_user_dep(request: Request):
    if _get_current_user is None:
        raise HTTPException(status_code=500, detail="Support module not initialized")
    # Accept httpOnly cookie session first, then Authorization: Bearer (fallback)
    from fastapi.security.http import HTTPAuthorizationCredentials
    from auth_cookie import extract_token
    token = extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    return await _get_current_user(creds)


async def get_admin_user_dep(request: Request):
    if _get_admin_user is None:
        raise HTTPException(status_code=500, detail="Support module not initialized")
    user = await get_current_user_dep(request)
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=403, detail="Forbidden")
    return user

# Upload directory
def _resolve_upload_dir() -> Path:
    """Pick an upload directory that exists and is writable.

    Tries: env var SUPPORT_UPLOAD_DIR → /app/backend/uploads/support →
    relative-to-this-file backend/uploads/support → /var/www/gramcity/...
    → /tmp/gramcity-uploads as last resort. The path is mkdir'd on the way.
    """
    candidates = []
    env_dir = os.environ.get("SUPPORT_UPLOAD_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    here = Path(__file__).resolve().parent
    candidates.extend([
        Path("/app/backend/uploads/support"),
        here / "uploads" / "support",
        Path("/var/www/gramcity/backend/uploads/support"),
        Path("/srv/gramcity/backend/uploads/support"),
        Path("/tmp/gramcity-uploads/support"),
    ])
    for p in candidates:
        try:
            p.mkdir(parents=True, exist_ok=True)
            # Write-test
            probe = p / ".write_probe"
            probe.write_bytes(b"")
            probe.unlink(missing_ok=True)
            return p
        except Exception:
            continue
    # If everything failed return /tmp (which mkdir above should always succeed) — but as a final guard
    return Path("/tmp")


UPLOAD_DIR = _resolve_upload_dir()
MAX_UPLOAD_SIZE = 5 * 1024 * 1024  # 5MB
# iPhone Safari sends HEIC/HEIF by default, Android / desktop Chrome may send
# WebP. Older clients can also leave content-type as "application/octet-stream".
# We accept the common image MIMEs explicitly AND fall back to extension-based
# detection so a missing/wrong content-type doesn't break the upload.
ALLOWED_IMAGE_TYPES = {
    "image/png", "image/jpeg", "image/jpg", "image/pjpeg",
    "image/webp", "image/gif",
    "image/heic", "image/heif",
    "image/heic-sequence", "image/heif-sequence",
}
ALLOWED_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".heif"}

# Constants
MAX_AGENT_ACTIVE_CHATS = 3
USER_MAX_CHATS_PER_HOUR = 3
USER_COOLDOWN_AFTER_CLOSE_SECONDS = 5 * 60  # 5 minutes
AGENT_INACTIVITY_MINUTES = 20
USER_INACTIVITY_MINUTES = 20  # (not used: support chats are no longer auto-closed — auto_close_user_inactive_chats is not scheduled)
HIDDEN_PATH = "sys-ops-panel-x9k2m7q"


def init_support(database, get_current_user, get_admin_user, telegram_bot_getter=None):
    """Initialize support module from server.py"""
    global db, _get_current_user, _get_admin_user, _telegram_bot_getter
    db = database
    _get_current_user = get_current_user
    _get_admin_user = get_admin_user
    _telegram_bot_getter = telegram_bot_getter
    try:
        from willy import core as _willy
        _willy.init(database, ws_manager=ws_manager, notify_telegram=_notify_telegram, agent_panel_url=agent_panel_url,
                    agent_panel_markup=agent_panel_markup)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Willy GRAM init failed: {e}")


async def _willy_on() -> bool:
    try:
        from willy import core as _willy
        return await _willy.is_on(db)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Willy GRAM unavailable: {e}")
        return False


async def _willy_reply(chat: dict, msg: dict, user_doc: dict, tg: bool = False) -> list:
    """Willy GRAM answers a player's message in a chat he is handling (status "bot"). Never raises: if he fails,
    the chat goes to people."""
    try:
        from willy import core as _willy
        return await _willy.on_user_message(db, chat, msg, user_doc, tg=tg)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Willy GRAM failed, chat goes to people: {e}")
        try:
            from willy import core as _willy
            await _willy.handoff(db, chat, user_doc, "offline", (user_doc or {}).get("language") or "en", q=msg.get("content", ""))
        except Exception:
            await db.support_chats.update_one({"id": chat["id"], "status": "bot"},
                                              {"$set": {"status": "new", "mode": "human", "handoff_reason": "offline"}})
        return []


_WILLY_TASKS: set = set()


def _willy_in_background(chat: dict, msg: dict, user_doc: dict) -> None:
    """Willy answers AFTER the player's message is saved and returned: the player sees his message at once, «Willy GRAM
    печатает» meanwhile, and the replies come over the socket (the 7-s poll is the fallback). Before, the request
    waited for the whole answer (GitBook AI + translation — up to a minute) and could end in a gateway timeout: the
    player got an error while the answer still came."""
    async def run():
        try:
            await _willy_reply(chat, msg, user_doc)
        finally:
            try:
                fresh = await db.support_chats.find_one({"id": chat["id"]}, {"_id": 0})
                await ws_manager.send_to_user(chat["user_id"], {"type": "willy_done", "chat_id": chat["id"], "chat": fresh})
            except Exception as e:  # noqa: BLE001
                logger.debug(f"willy_done push: {e}")
    t = asyncio.create_task(run())
    _WILLY_TASKS.add(t)
    t.add_done_callback(_WILLY_TASKS.discard)


# ==================== MODELS ====================

class CreateChatRequest(BaseModel):
    initial_message: Optional[str] = None


class SendMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    # Agent-only: when set (and != "ru"), the agent's Russian `content` is
    # translated into this language before being stored/sent to the user.
    target_lang: Optional[str] = None


# Support translation: supported target languages (project's 8 languages).
SUPPORT_LANGS = {"ru", "en", "es", "zh", "fr", "de", "ja", "ko", "id"}


class TranslateMessageRequest(BaseModel):
    target_lang: str = "ru"


class RateChatRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)


def _hours_doc(h: Optional[Dict[str, Any]]) -> Optional[dict]:
    """«Часы ответа» of an agent: {days: [0=Пн … 6=Вс], from: "HH:MM", to: "HH:MM", tz: IANA}. Willy GRAM tells the
    player when to expect an answer from these. No language field: agents always write in Russian."""
    if h is None:
        return None
    import re as _re
    f, t, tz = str(h.get("from") or ""), str(h.get("to") or ""), str(h.get("tz") or "Europe/Moscow")
    ok = lambda v: bool(_re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", v))  # noqa: E731
    if not ok(f) or not ok(t):
        raise HTTPException(status_code=400, detail="Время — в формате ЧЧ:ММ")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(tz)
    except Exception:
        raise HTTPException(status_code=400, detail="Неизвестный часовой пояс")
    try:
        days = sorted({int(d) for d in (h.get("days") or []) if 0 <= int(d) <= 6})
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Дни — числа 0–6")
    return {"days": days, "from": f, "to": t, "tz": tz}


class AddAgentRequest(BaseModel):
    telegram_id: str
    display_name: str
    avatar_url: Optional[str] = None
    hours: Optional[Dict[str, Any]] = None


class UpdateAgentRequest(BaseModel):
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    hours: Optional[Dict[str, Any]] = None


# ==================== WEBSOCKET MANAGERS ====================

class SupportWSManager:
    """WebSocket connections of support users and agents. Messages also go to the other processes of the server
    (core/bus.py); every process tells the others which users and agents are connected to it."""
    PRESENCE_S = presence.FLUSH_S

    def __init__(self):
        # user_id -> set of WebSocket
        self.user_conns: Dict[str, set] = {}
        # agent telegram_id -> set of WebSocket
        self.agent_conns: Dict[str, set] = {}
        self._others: Dict[str, tuple] = {}          # another process -> (when it told us, its users, its agents)

    async def connect_user(self, ws: WebSocket, user_id: str, accept: bool = True):
        if accept:
            await ws.accept()
        self.user_conns.setdefault(user_id, set()).add(ws)
        self.tell_presence()

    async def connect_agent(self, ws: WebSocket, agent_tg_id: str, accept: bool = True):
        if accept:
            await ws.accept()
        self.agent_conns.setdefault(agent_tg_id, set()).add(ws)
        self.tell_presence()

    def _drop(self, conns: Dict[str, set], key: str, ws: WebSocket):
        left = conns.get(key)
        if left is not None:
            left.discard(ws)
            if not left:
                conns.pop(key, None)
                self.tell_presence()

    def disconnect_user(self, ws: WebSocket, user_id: str):
        self._drop(self.user_conns, user_id, ws)

    def disconnect_agent(self, ws: WebSocket, agent_tg_id: str):
        self._drop(self.agent_conns, agent_tg_id, ws)

    def tell_presence(self):
        bus.publish("support.presence", [bus.INSTANCE, list(self.user_conns), list(self.agent_conns)])

    def repeat_presence(self):
        """Said again and again: a process that started later must know it too, and one that died is forgotten."""
        if self.user_conns or self.agent_conns:
            self.tell_presence()

    def _presence_of_other(self, item):
        self._others[item[0]] = (time.monotonic(), set(item[1]), set(item[2]))

    def _online(self, here: Dict[str, set], which: int) -> set:
        fresh = time.monotonic() - 3 * self.PRESENCE_S
        return set(here).union(*(o[which] for o in self._others.values() if o[0] > fresh))

    def is_user_online(self, user_id: str) -> bool:
        return user_id in self._online(self.user_conns, 1)

    def online_agents(self) -> set:
        return self._online(self.agent_conns, 2)

    async def _send(self, conns: Dict[str, set], key: str, payload: dict):
        sockets = {ws: ws for ws in conns.get(key, ())}
        for ws in await send_to_all(sockets, payload):
            self._drop(conns, key, ws)

    async def _user_here(self, item):
        await self._send(self.user_conns, *item)

    async def _agent_here(self, item):
        await self._send(self.agent_conns, *item)

    async def _agents_here(self, payload):
        for agent_id in list(self.agent_conns):
            await self._send(self.agent_conns, agent_id, payload)

    async def send_to_user(self, user_id: str, payload: dict):
        bus.publish("support.user", [user_id, payload])
        await self._user_here([user_id, payload])

    async def send_to_agent(self, agent_tg_id: str, payload: dict):
        bus.publish("support.agent", [agent_tg_id, payload])
        await self._agent_here([agent_tg_id, payload])

    async def broadcast_to_all_agents(self, payload: dict):
        bus.publish("support.agents", payload)
        await self._agents_here(payload)


ws_manager = SupportWSManager()
presence.also.append(ws_manager.repeat_presence)
bus.subscribe("support.presence", ws_manager._presence_of_other)
bus.subscribe("support.user", ws_manager._user_here)
bus.subscribe("support.agent", ws_manager._agent_here)
bus.subscribe("support.agents", ws_manager._agents_here)


# ==================== HELPERS ====================

async def _ensure_settings():
    """Ensure support_settings doc exists"""
    settings = await db.support_settings.find_one({"_id": "main"})
    if not settings:
        await db.support_settings.insert_one({
            "_id": "main",
            "hidden_path": HIDDEN_PATH,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        settings = {"hidden_path": HIDDEN_PATH}
    return settings


async def _get_agent_by_tg(tg_id: str) -> Optional[dict]:
    if not tg_id:
        return None
    return await db.support_agents.find_one({"telegram_id": str(tg_id)}, {"_id": 0})


async def _is_user_agent_or_admin(user_doc: dict) -> bool:
    """Check whether a user (by their telegram_id link) is a support agent or admin."""
    if not user_doc:
        return False
    # If this is an agent-only auth dict, allow
    if user_doc.get("_is_agent_only"):
        return True
    if user_doc.get("is_admin"):
        return True
    tg_chat_id = user_doc.get("telegram_chat_id") or user_doc.get("telegram_id")
    if tg_chat_id:
        agent = await _get_agent_by_tg(str(tg_chat_id))
        if agent and not agent.get("is_removed"):
            return True
    return False


async def require_support_agent(request: Request):
    """Dependency: accept either main JWT (admin) or support_jwt (agent)."""
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=404, detail="Not found")
    token = auth.split(" ", 1)[1].strip()

    # Try as support_jwt first
    try:
        import jwt as _jwt
        from jwt import PyJWTError as _JWTError
        from security_middleware import get_or_generate_jwt_secret
        secret = get_or_generate_jwt_secret()
        try:
            payload = _jwt.decode(token, secret, algorithms=["HS256"], options={"verify_aud": False})
            if payload.get("aud") == "support_agent" and payload.get("agent_tg_id"):
                tg_id = str(payload["agent_tg_id"])
                # Validate session_id stored on agent doc
                agent_doc = await db.support_agents.find_one({"telegram_id": tg_id, "is_removed": {"$ne": True}}, {"_id": 0})
                if not agent_doc:
                    raise HTTPException(status_code=401, detail="Agent removed")
                if agent_doc.get("session_id") and payload.get("sid") and agent_doc["session_id"] != payload["sid"]:
                    raise HTTPException(status_code=401, detail="SESSION_OVERRIDDEN")
                # Return identity in same shape as user_doc
                return {
                    "id": agent_doc.get("id"),
                    "telegram_chat_id": tg_id,
                    "telegram_id": tg_id,
                    "is_admin": False,
                    "_is_agent_only": True,
                    "agent_doc": agent_doc,
                }
        except _JWTError:
            pass
    except Exception:
        pass

    # Fallback: try as main project JWT (admin)
    try:
        from fastapi.security.http import HTTPAuthorizationCredentials
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        if _get_current_user is None:
            raise HTTPException(status_code=500, detail="Support not initialized")
        user = await _get_current_user(creds)
        user_doc = user.dict() if hasattr(user, "dict") else dict(user) if user else {}
        if user_doc.get("id"):
            full = await db.users.find_one({"id": user_doc["id"]}, {"_id": 0})
            if full:
                user_doc = full
        if not await _is_user_agent_or_admin(user_doc):
            raise HTTPException(status_code=404, detail="Not found")
        return user_doc
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")


def _system_msg(chat_id: str, text_key: str, text: str, extra: dict = None) -> dict:
    """Create a system message"""
    return {
        "id": str(uuid.uuid4()),
        "chat_id": chat_id,
        "sender_type": "system",
        "sender_id": "system",
        "content": text,
        "system_key": text_key,
        "system_extra": extra or {},
        "image_url": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


async def _notify_telegram(user_doc: dict, message: str, link: str = None, reply_markup: dict = None):
    """Send Telegram notification to a user if their WebApp is closed."""
    try:
        if not _telegram_bot_getter:
            return
        bot = _telegram_bot_getter()
        if not bot:
            return
        chat_id = user_doc.get("telegram_chat_id") or user_doc.get("telegram_id")
        if not chat_id:
            return
        full = message
        if link:
            full = f"{message}\n\n<a href=\"{link}\">Открыть</a>"
        await bot.send_message(chat_id, full, reply_markup=reply_markup)
    except Exception as e:
        logger.debug(f"telegram notify failed: {e}")


async def _tg_typing_while(user_doc: dict, coro):
    """«Willy GRAM печатает…» in the player's Telegram chat while Willy (or the GitBook AI) prepares the reply."""
    bot = None
    try:
        bot = _telegram_bot_getter() if _telegram_bot_getter else None
    except Exception:  # noqa: BLE001
        bot = None
    chat_id = (user_doc or {}).get("telegram_chat_id") or (user_doc or {}).get("telegram_id")
    if not bot or not chat_id or not hasattr(bot, "send_chat_action"):
        return await coro

    async def keep():
        while True:
            await bot.send_chat_action(chat_id, "typing")
            await asyncio.sleep(4.5)
    task = asyncio.create_task(keep())
    try:
        return await coro
    finally:
        task.cancel()


@support_router.post("/chat/{chat_id}/willy/human")
async def user_willy_human(chat_id: str, current_user=Depends(get_current_user_dep)):
    """«Связаться со специалистом» — only under Willy's «на этот вопрос я ответить не могу» (no button otherwise)."""
    from willy import core as _willy
    chat, user_doc = await _own_chat(chat_id, current_user)
    return await _willy_payload(chat_id, await _willy.call_human(db, chat, user_doc))


async def call_human_from_telegram(telegram_chat_id: str) -> dict:
    """The same button in the Telegram bot (callback «support_human»)."""
    tg = str(telegram_chat_id)
    user_doc = await db.users.find_one({"$or": [{"telegram_chat_id": tg}, {"telegram_id": tg}]}, {"_id": 0})
    if not user_doc:
        return {"status": "not_linked"}
    chat = await db.support_chats.find_one({"user_id": user_doc["id"], "status": "bot"}, {"_id": 0})
    if not chat:
        return {"status": "no_active"}
    from willy import core as _willy
    await _willy.call_human(db, chat, user_doc, tg=True)
    return {"status": "ok"}


async def _resolve_public_url() -> str:
    """Best-effort public site URL for building support deep-links."""
    try:
        s = await db.support_settings.find_one({"_id": "main"})
        if s and s.get("public_url") and not _is_bot_link(str(s["public_url"])):
            return str(s["public_url"]).rstrip("/")
    except Exception:
        pass
    import os
    for k in ("PUBLIC_APP_URL", "BACKEND_URL", "PUBLIC_URL", "FRONTEND_URL",
              "REACT_APP_BACKEND_URL"):
        v = os.environ.get(k)
        if v and v.startswith("https://"):
            return v.rstrip("/")
    # Fallback: read REACT_APP_BACKEND_URL from frontend/.env (same layout the
    # Telegram bot uses). This is what the preview/prod environment ships.
    import pathlib as _pl
    _here = _pl.Path(__file__).resolve().parent
    for _p in ("/app/frontend/.env", str(_here.parent / "frontend" / ".env"),
               "/var/www/gramcity/frontend/.env"):
        try:
            with open(_p, "r") as _f:
                for _line in _f:
                    if _line.startswith("REACT_APP_BACKEND_URL="):
                        v = _line.split("=", 1)[1].strip().strip('"').strip("'").rstrip("/")
                        if v.startswith("https://"):
                            return v
        except Exception:
            continue
    return ""


async def _support_reply_markup_for_user(user_id: str) -> tuple:
    """Build (localized_text, inline_keyboard) for the 'support replied' push:
    a button that opens the support window in the Mini App; the text is in the
    language the user picked in the bot."""
    from telegram_bot import TelegramBot  # for SUPPORT_L strings
    # bot language from telegram_mappings
    user_doc = await db.users.find_one(
        {"id": user_id},
        {"_id": 0, "telegram_chat_id": 1, "telegram_id": 1, "language": 1},
    )
    tg = str((user_doc or {}).get("telegram_chat_id") or (user_doc or {}).get("telegram_id") or "")
    lang = (user_doc or {}).get("language") or "ru"
    if tg:
        tg_map = await db.telegram_mappings.find_one({"chat_id": tg}, {"_id": 0, "language": 1})
        if tg_map and tg_map.get("language"):
            lang = tg_map["language"]

    def _sl(key):
        d = TelegramBot.SUPPORT_L.get(key, {})
        return d.get(lang) or d.get("en") or ""

    text = _sl("reply_notify") or "💬 Support replied to you!"
    # The support chat inside the Mini App (startapp=go-support → /support-only); Telegram itself signs the player in.
    from core.miniapp_links import miniapp_url
    keyboard = {"inline_keyboard": [[
        {"text": _sl("open_window") or "🛟 Support", "url": await miniapp_url(db, "support")}
    ]]}
    return text, keyboard


# ==================== USER ENDPOINTS ====================

async def create_support_message_from_telegram(telegram_chat_id: str, content: str) -> dict:
    """Ingest a message sent via the Telegram bot into the SAME support inbox
    the website uses (support_chats / support_messages), so agents see it
    identically. Reuses the user's open chat or creates a new one.

    Returns {"status": "ok"|"not_linked"|"empty", ...}.
    """
    tg = str(telegram_chat_id)
    user_doc = await db.users.find_one(
        {"$or": [{"telegram_chat_id": tg}, {"telegram_id": tg}]}, {"_id": 0}
    )
    if not user_doc:
        return {"status": "not_linked"}

    content = (content or "").strip()[:2000]
    if not content:
        return {"status": "empty"}

    user_id = user_doc.get("id")
    # Prefer Telegram-side handle so agents see the same name as in the bot.
    tg_map = await db.telegram_mappings.find_one(
        {"chat_id": tg}, {"_id": 0, "first_name": 1, "username": 1}
    )
    tg_first = None
    if tg_map:
        tg_first = tg_map.get("first_name") or tg_map.get("username")
    username = (
        tg_first
        or user_doc.get("telegram_username")
        or user_doc.get("username")
        or user_doc.get("display_name")
        or "User"
    )
    now = datetime.now(timezone.utc)

    chat = await db.support_chats.find_one(
        {"user_id": user_id, "status": {"$in": ["bot", "new", "active"]}}, {"_id": 0}
    )
    created = False
    willy = (not chat) and await _willy_on()
    if not chat:
        chat_id = str(uuid.uuid4())
        chat = {
            "id": chat_id,
            "short_id": chat_id.split("-")[0].upper(),
            "user_id": user_id,
            "user_username": username,
            "agent_id": None,
            "agent_tg_id": None,
            "agent_name": None,
            "status": "bot" if willy else "new",
            "mode": "bot" if willy else "human",
            "created_at": now.isoformat(),
            "first_msg_at": now.isoformat(),
            "claimed_at": None,
            "closed_at": None,
            "last_activity": now.isoformat(),
            "user_last_activity": now.isoformat(),
            "rating": None,
            "messages_count": 0,
            "unread_for_user": 0,
            "unread_for_agent": 1,
            "source": "telegram_bot",
        }
        await db.support_chats.insert_one(chat.copy())
        _cm = _system_msg(chat_id, "chat_created", "Чат создан")
        _cm["created_at"] = (now - timedelta(milliseconds=5)).isoformat()
        await db.support_messages.insert_one(_cm.copy())
        created = True

    chat_id = chat["id"]
    msg = {
        "id": str(uuid.uuid4()),
        "chat_id": chat_id,
        "sender_type": "user",
        "sender_id": user_id,
        "sender_name": username,
        "content": content,
        "image_url": None,
        "created_at": now.isoformat(),
    }
    await db.support_messages.insert_one(msg.copy())
    upd = {"last_activity": now.isoformat(), "user_last_activity": now.isoformat()}
    if not chat.get("first_msg_at"):
        upd["first_msg_at"] = now.isoformat()
    await db.support_chats.update_one(
        {"id": chat_id}, {"$set": upd, "$inc": {"messages_count": 1, "unread_for_agent": 1}}
    )

    if chat.get("status") == "new" and await _willy_on():
        try:
            from willy import core as _willy
            chat = {**chat, **(await _willy.take_back_waiting(db, {**chat, "id": chat_id}) or {})}
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Willy take-back (bot): {e}")
    if chat.get("status") == "bot":
        # Willy GRAM answers first (in the bot too); agents are called only when he hands the chat over.
        await _tg_typing_while(user_doc, _willy_reply({**chat, "id": chat_id}, msg, user_doc, tg=True))
        return {"status": "ok", "chat_id": chat_id, "created": created, "willy": True}

    # Notify agents identically to the website flow.
    if created:
        await ws_manager.broadcast_to_all_agents(
            {"type": "new_chat", "chat": {**chat, "first_msg_at": now.isoformat()}}
        )
    if chat.get("agent_tg_id"):
        await ws_manager.send_to_agent(
            chat["agent_tg_id"], {"type": "new_message", "chat_id": chat_id, "message": msg}
        )
    else:
        await ws_manager.broadcast_to_all_agents(
            {"type": "chat_updated", "chat_id": chat_id, "preview": content[:80]}
        )

    try:
        agents = await db.support_agents.find({"is_removed": {"$ne": True}}, {"_id": 0}).to_list(100)
        for ag in agents:
            await _notify_telegram(
                {"telegram_chat_id": ag.get("telegram_id")},
                f"💬 Сообщение в поддержку от {username} (через Telegram)",
            )
    except Exception as e:
        logger.debug(f"agent tg notify failed: {e}")

    return {"status": "ok", "chat_id": chat_id, "created": created}


async def get_active_support_chat_from_telegram(telegram_chat_id: str) -> Optional[dict]:
    """Return the user's open (new|active) support chat, or None. Used by the
    Telegram bot to show session status."""
    tg = str(telegram_chat_id)
    user_doc = await db.users.find_one(
        {"$or": [{"telegram_chat_id": tg}, {"telegram_id": tg}]}, {"_id": 0, "id": 1}
    )
    if not user_doc:
        return None
    return await db.support_chats.find_one(
        {"user_id": user_doc["id"], "status": {"$in": ["bot", "new", "active"]}}, {"_id": 0}
    )


async def close_support_chat_from_telegram(telegram_chat_id: str) -> dict:
    """Close (archive) the user's open support chat from the Telegram bot.
    Mirrors the website 'close chat' action so agents see it consistently."""
    tg = str(telegram_chat_id)
    user_doc = await db.users.find_one(
        {"$or": [{"telegram_chat_id": tg}, {"telegram_id": tg}]}, {"_id": 0, "id": 1}
    )
    if not user_doc:
        return {"status": "not_linked"}
    chat = await db.support_chats.find_one(
        {"user_id": user_doc["id"], "status": {"$in": ["bot", "new", "active"]}}, {"_id": 0}
    )
    if not chat:
        return {"status": "no_active"}
    now = datetime.now(timezone.utc)
    await db.support_chats.update_one(
        {"id": chat["id"]},
        {"$set": {"status": "archived", "closed_at": now.isoformat(), "last_activity": now.isoformat()}},
    )
    await db.support_messages.insert_one(
        _system_msg(chat["id"], "chat_closed", "Чат завершён пользователем").copy()
    )
    try:
        await ws_manager.broadcast_to_all_agents({"type": "chat_closed", "chat_id": chat["id"]})
        if chat.get("agent_tg_id"):
            await ws_manager.send_to_agent(chat["agent_tg_id"], {"type": "chat_closed", "chat_id": chat["id"]})
    except Exception as e:
        logger.debug(f"close broadcast failed: {e}")
    return {"status": "ok", "chat_id": chat["id"]}


@support_router.get("/config")
async def support_user_config(current_user=Depends(get_current_user_dep)):
    """Return public support config for user (no hidden_path)."""
    return {
        "max_active": 1,
        "max_chats_per_hour": USER_MAX_CHATS_PER_HOUR,
        "cooldown_seconds": USER_COOLDOWN_AFTER_CLOSE_SECONDS,
    }


@support_router.get("/chats")
async def user_list_chats(current_user=Depends(get_current_user_dep)):
    """List user's chats (active + closed)."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    chats = await db.support_chats.find({"user_id": user_id}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return {"chats": chats}


@support_router.post("/chat/create")
async def user_create_chat(data: CreateChatRequest, current_user=Depends(get_current_user_dep)):
    """Create new support chat (with rate-limits + max-1-active)."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")

    # Check for existing active chat
    existing_active = await db.support_chats.find_one({
        "user_id": user_id,
        "status": {"$in": ["bot", "new", "active"]},
    })
    if existing_active:
        raise HTTPException(status_code=400, detail="У вас уже есть активный чат")

    now = datetime.now(timezone.utc)

    # Rate limit: max 3 chats / hour
    one_hour_ago = (now - timedelta(hours=1)).isoformat()
    recent_count = await db.support_chats.count_documents({
        "user_id": user_id,
        "created_at": {"$gte": one_hour_ago},
    })
    if recent_count >= USER_MAX_CHATS_PER_HOUR:
        raise HTTPException(status_code=429, detail=f"Лимит {USER_MAX_CHATS_PER_HOUR} чатов в час")

    # Cooldown after close
    last_closed = await db.support_chats.find_one(
        {"user_id": user_id, "status": "archived"},
        sort=[("closed_at", -1)],
    )
    if last_closed and last_closed.get("closed_at"):
        try:
            closed_dt = datetime.fromisoformat(str(last_closed["closed_at"]).replace("Z", "+00:00"))
            if closed_dt.tzinfo is None:
                closed_dt = closed_dt.replace(tzinfo=timezone.utc)
            delta = (now - closed_dt).total_seconds()
            if delta < USER_COOLDOWN_AFTER_CLOSE_SECONDS:
                remaining = int(USER_COOLDOWN_AFTER_CLOSE_SECONDS - delta)
                raise HTTPException(status_code=429, detail=f"Создать новый чат можно через {remaining} сек")
        except HTTPException:
            raise
        except Exception:
            pass

    chat_id = str(uuid.uuid4())
    short_id = chat_id.split("-")[0].upper()

    # Get user info. Prefer Telegram name when the account is linked so the
    # agent sees the same handle as in the bot conversation.
    user_doc = await db.users.find_one({"id": user_id}, {"_id": 0})
    if user_doc:
        tg_chat = str(user_doc.get("telegram_chat_id") or user_doc.get("telegram_id") or "")
        tg_first = None
        if tg_chat:
            tg_map = await db.telegram_mappings.find_one(
                {"chat_id": tg_chat}, {"_id": 0, "first_name": 1, "username": 1}
            )
            if tg_map:
                tg_first = tg_map.get("first_name") or tg_map.get("username")
        username = (
            tg_first
            or user_doc.get("telegram_username")
            or user_doc.get("username")
            or user_doc.get("display_name")
            or "User"
        )
    else:
        username = "User"

    willy = bool(data.initial_message) and await _willy_on()
    chat = {
        "id": chat_id,
        "short_id": short_id,
        "user_id": user_id,
        "user_username": username,
        "agent_id": None,
        "agent_tg_id": None,
        "agent_name": None,
        "status": "bot" if willy else "new",
        "mode": "bot" if willy else "human",
        "created_at": now.isoformat(),
        "first_msg_at": None,
        "claimed_at": None,
        "closed_at": None,
        "last_activity": now.isoformat(),
        "user_last_activity": now.isoformat(),
        "rating": None,
        "messages_count": 0,
        "unread_for_user": 0,
        "unread_for_agent": 1 if data.initial_message else 0,
    }
    await db.support_chats.insert_one(chat.copy())

    # Add system message (a moment before the first message, so «Чат создан» is always on top)
    sys_msg = _system_msg(chat_id, "chat_created", "Чат создан")
    sys_msg["created_at"] = (now - timedelta(milliseconds=5)).isoformat()
    await db.support_messages.insert_one(sys_msg.copy())

    # Add initial user message if provided
    user_msg = None
    if data.initial_message:
        user_msg = {
            "id": str(uuid.uuid4()),
            "chat_id": chat_id,
            "sender_type": "user",
            "sender_id": user_id,
            "sender_name": username,
            "content": data.initial_message[:2000],
            "image_url": None,
            "created_at": now.isoformat(),
        }
        await db.support_messages.insert_one(user_msg.copy())
        await db.support_chats.update_one(
            {"id": chat_id},
            {"$set": {"first_msg_at": now.isoformat()}, "$inc": {"messages_count": 1}},
        )

    if willy and user_msg:
        # Willy GRAM answers first; people are called only if he hands the chat over.
        _willy_in_background({**chat, "first_msg_at": now.isoformat()}, user_msg, user_doc or {"id": user_id})
        fresh = await db.support_chats.find_one({"id": chat_id}, {"_id": 0}) or chat
        return {"chat": fresh, "replies": [], "willy_pending": True}

    # Notify all agents
    await ws_manager.broadcast_to_all_agents({
        "type": "new_chat",
        "chat": {**chat, "first_msg_at": now.isoformat() if data.initial_message else None},
    })

    # Telegram notify agents who set up bot
    try:
        agents = await db.support_agents.find({"is_removed": {"$ne": True}}, {"_id": 0}).to_list(100)
        for ag in agents:
            _url = await agent_panel_url(ag.get("telegram_id"))
            await _notify_telegram(
                {"telegram_chat_id": ag.get("telegram_id")},
                f"🆕 Новый чат поддержки от {username}",
                reply_markup=agent_panel_markup(_url),
            )
    except Exception as e:
        logger.debug(f"agent tg notify failed: {e}")

    return {"chat": {**chat, "first_msg_at": now.isoformat() if data.initial_message else None}}


@support_router.get("/chat/{chat_id}/messages")
async def user_get_messages(chat_id: str, current_user=Depends(get_current_user_dep)):
    """Get messages of chat (only owner)."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    chat = await db.support_chats.find_one({"id": chat_id, "user_id": user_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    msgs = await db.support_messages.find({"chat_id": chat_id, "agent_only": {"$ne": True}},
                                          {"_id": 0, "original_content": 0, "translations": 0}).sort("created_at", 1).to_list(500)
    return {"chat": chat, "messages": msgs}


@support_router.post("/chat/{chat_id}/message")
async def user_send_message(chat_id: str, data: SendMessageRequest, current_user=Depends(get_current_user_dep)):
    """User sends a message in their chat."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    chat = await db.support_chats.find_one({"id": chat_id, "user_id": user_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat["status"] == "archived":
        raise HTTPException(status_code=400, detail="Чат завершён")

    now = datetime.now(timezone.utc)
    user_doc = await db.users.find_one({"id": user_id}, {"_id": 0})
    username = (user_doc.get("username") or user_doc.get("display_name") or "User") if user_doc else "User"

    msg = {
        "id": str(uuid.uuid4()),
        "chat_id": chat_id,
        "sender_type": "user",
        "sender_id": user_id,
        "sender_name": username,
        "content": data.content[:2000],
        "image_url": None,
        "created_at": now.isoformat(),
    }
    await db.support_messages.insert_one(msg.copy())
    update_fields = {"last_activity": now.isoformat(), "user_last_activity": now.isoformat()}
    if not chat.get("first_msg_at"):
        update_fields["first_msg_at"] = now.isoformat()
    await db.support_chats.update_one({"id": chat_id}, {"$set": update_fields, "$inc": {"messages_count": 1, "unread_for_agent": 1}})

    if chat["status"] == "new" and await _willy_on():
        # nobody took the chat for an hour: Willy answers again meanwhile instead of silence
        try:
            from willy import core as _willy
            chat = await _willy.take_back_waiting(db, chat) or chat
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Willy take-back: {e}")
    if chat["status"] == "bot":
        _willy_in_background(chat, msg, user_doc or {"id": user_id})
        return {"message": msg, "replies": [], "chat": chat, "willy_pending": True}

    # Notify agent
    if chat.get("agent_tg_id"):
        await ws_manager.send_to_agent(chat["agent_tg_id"], {"type": "new_message", "chat_id": chat_id, "message": msg})
    else:
        # Notify all agents in queue
        await ws_manager.broadcast_to_all_agents({"type": "chat_updated", "chat_id": chat_id, "preview": msg["content"][:80]})

    return {"message": msg}


class WillyFeedbackRequest(BaseModel):
    message_id: str
    helped: bool


class WillyPickRequest(BaseModel):
    message_id: str
    answer_id: str


async def _own_chat(chat_id: str, current_user) -> tuple:
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    chat = await db.support_chats.find_one({"id": chat_id, "user_id": user_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    user_doc = await db.users.find_one({"id": user_id}, {"_id": 0}) or {"id": user_id}
    return chat, user_doc


async def _willy_payload(chat_id: str, replies: list) -> dict:
    return {"replies": replies, "chat": await db.support_chats.find_one({"id": chat_id}, {"_id": 0})}


@support_router.post("/chat/{chat_id}/willy/feedback")
async def user_willy_feedback(chat_id: str, data: WillyFeedbackRequest, current_user=Depends(get_current_user_dep)):
    """«Помогло» / «Не помогло» under Willy GRAM's answer (2× «Не помогло» → a human)."""
    from willy import core as _willy
    chat, user_doc = await _own_chat(chat_id, current_user)
    return await _willy_payload(chat_id, await _willy.feedback(db, chat, user_doc, data.message_id, data.helped))


@support_router.post("/chat/{chat_id}/willy/pick")
async def user_willy_pick(chat_id: str, data: WillyPickRequest, current_user=Depends(get_current_user_dep)):
    """A topic button of «О чём вопрос?»."""
    from willy import core as _willy
    chat, user_doc = await _own_chat(chat_id, current_user)
    return await _willy_payload(chat_id, await _willy.pick(db, chat, user_doc, data.message_id, data.answer_id))


@support_router.post("/chat/{chat_id}/upload")
async def user_upload_image(chat_id: str, file: UploadFile = File(...), current_user=Depends(get_current_user_dep)):
    """User uploads image."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    chat = await db.support_chats.find_one({"id": chat_id, "user_id": user_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat["status"] == "archived":
        raise HTTPException(status_code=400, detail="Чат завершён")

    return await _handle_upload(chat_id, file, sender_type="user", sender_id=user_id)


@support_router.post("/chat/{chat_id}/mark-read")
async def user_mark_read(chat_id: str, current_user=Depends(get_current_user_dep)):
    """Reset unread_for_user counter."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    res = await db.support_chats.update_one({"id": chat_id, "user_id": user_id}, {"$set": {"unread_for_user": 0}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Chat not found")
    return {"status": "ok"}


@support_router.post("/chat/{chat_id}/rate")
async def user_rate_chat(chat_id: str, data: RateChatRequest, current_user=Depends(get_current_user_dep)):
    """Submit rating for closed chat."""
    user_id = current_user.id if hasattr(current_user, "id") else current_user.get("id")
    chat = await db.support_chats.find_one({"id": chat_id, "user_id": user_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat["status"] != "archived":
        raise HTTPException(status_code=400, detail="Можно оценить только завершённый чат")
    if chat.get("rating") is not None:
        raise HTTPException(status_code=400, detail="Уже оценено")

    await db.support_chats.update_one({"id": chat_id}, {"$set": {"rating": int(data.rating)}})

    # Update agent stats
    if chat.get("agent_tg_id"):
        await db.support_agents.update_one(
            {"telegram_id": chat["agent_tg_id"]},
            {"$inc": {"rating_sum": int(data.rating), "rating_count": 1}},
        )
        # Track per-star distribution
        await db.support_agents.update_one(
            {"telegram_id": chat["agent_tg_id"]},
            {"$inc": {f"rating_dist.s{data.rating}": 1}},
        )

    # System message
    sys = _system_msg(chat_id, "chat_rated", f"Оценка пользователя: {'⭐' * int(data.rating)}", {"rating": int(data.rating)})
    await db.support_messages.insert_one(sys.copy())

    return {"status": "ok"}


class AgentExchangeBody(BaseModel):
    login_session: str
    password: str = Field(..., min_length=6, max_length=128)


def _make_support_jwt(agent_tg_id: str, session_id: str) -> str:
    import jwt as _jwt
    from security_middleware import get_or_generate_jwt_secret
    secret = get_or_generate_jwt_secret()
    payload = {
        "aud": "support_agent",
        "agent_tg_id": str(agent_tg_id),
        "sid": session_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
    }
    return _jwt.encode(payload, secret, algorithm="HS256")


async def issue_agent_login_token(telegram_id: str) -> Optional[str]:
    """Called from the Telegram bot. Generates one-time login token for an agent.

    Returns the token string, or None if telegram_id is not a registered agent.
    Token TTL = 10 minutes, single-use.
    """
    if db is None:
        # Bot process forgot to call init_support() — never blow up /start.
        logger.warning("issue_agent_login_token: support db not initialised; skipping")
        return None
    agent = await db.support_agents.find_one(
        {"telegram_id": str(telegram_id), "is_removed": {"$ne": True}},
        {"_id": 0},
    )
    if not agent:
        return None
    token = secrets.token_urlsafe(32)
    await db.support_login_tokens.insert_one({
        "token": token,
        "agent_tg_id": str(telegram_id),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
        "used_at": None,
    })
    return token


def _is_bot_link(u: str) -> bool:
    """t.me / telegram.me links open the BOT — never a base for the agent panel."""
    try:
        from urllib.parse import urlparse
        h = (urlparse(u).hostname or "").lower()
        return h in ("t.me", "telegram.me", "telegram.dog") or h.endswith(".t.me")
    except Exception:
        return False


async def agent_site_base() -> str:
    """The site (scheme + domain) the support AGENT opens — not the players' bot link.
    Админка → Поддержка → «Сайт для агентов поддержки»; if empty — «Публичный URL бота»; then the env / frontend .env."""
    try:
        s = await db.support_settings.find_one({"_id": "main"}) or {}
    except Exception:
        s = {}
    for v in (s.get("agent_site_url"), s.get("public_url")):
        v = str(v or "").strip().rstrip("/")
        if v.startswith("http") and not _is_bot_link(v):
            return v
    v = await _resolve_public_url()
    return v if v and not _is_bot_link(v) else ""


async def agent_panel_url(telegram_id: str, with_login: bool = True) -> str:
    """Full link to the agent panel on the SITE (hidden path), with a one-time login token (10 min)."""
    base = await agent_site_base()
    if not base:
        return ""
    try:
        s = await db.support_settings.find_one({"_id": "main"}) or {}
    except Exception:
        s = {}
    url = f"{base}/{(s.get('hidden_path') or HIDDEN_PATH).strip('/')}"
    if with_login:
        tok = await issue_agent_login_token(str(telegram_id))
        if tok:
            url = f"{url}?login_token={tok}"
    return url


def agent_panel_markup(url: str) -> Optional[dict]:
    """ONE button with the link (opens the site in the browser) — what the agent taps."""
    if not url or not url.startswith("https://"):
        return None
    return {"inline_keyboard": [[{"text": "🛡 Открыть панель агента", "url": url}]]}


@support_agent_router.post("/auth/exchange")
async def agent_auth_exchange(payload: Dict[str, Any]):
    """Consume a one-time login_token (from bot link). Returns short-lived login_session.
    The login_session is then used to either set-password (first time) or login (subsequent).
    """
    token = (payload or {}).get("token")
    if not token:
        raise HTTPException(status_code=400, detail="token required")
    rec = await db.support_login_tokens.find_one_and_update(
        {"token": token, "used_at": None},
        {"$set": {"used_at": datetime.now(timezone.utc).isoformat()}},
    )
    if not rec:
        raise HTTPException(status_code=401, detail="Invalid or already used token")
    try:
        exp = datetime.fromisoformat(str(rec["expires_at"]).replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="Token expired")
    except HTTPException:
        raise
    except Exception:
        pass

    tg_id = str(rec["agent_tg_id"])
    agent = await db.support_agents.find_one({"telegram_id": tg_id, "is_removed": {"$ne": True}}, {"_id": 0})
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Create login session (short-lived, 10 min, single-use after password submission)
    login_session = secrets.token_urlsafe(24)
    await db.support_login_sessions.insert_one({
        "id": login_session,
        "agent_tg_id": tg_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
        "consumed": False,
    })

    needs_password = not agent.get("password_hash")
    return {
        "login_session": login_session,
        "telegram_id": tg_id,
        "display_name": agent.get("display_name"),
        "avatar_url": agent.get("avatar_url"),
        "needs_password": needs_password,
    }


async def _consume_login_session(login_session: str) -> str:
    """Validate & consume a login_session. Returns agent_tg_id or raises 401."""
    rec = await db.support_login_sessions.find_one_and_update(
        {"id": login_session, "consumed": False},
        {"$set": {"consumed": True}},
    )
    if not rec:
        raise HTTPException(status_code=401, detail="Invalid login session")
    try:
        exp = datetime.fromisoformat(str(rec["expires_at"]).replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="Session expired")
    except HTTPException:
        raise
    except Exception:
        pass
    return str(rec["agent_tg_id"])


@support_agent_router.post("/auth/set-password")
async def agent_set_password(body: AgentExchangeBody):
    """First-time password set. Login session consumed; returns support JWT."""
    tg_id = await _consume_login_session(body.login_session)
    agent = await db.support_agents.find_one({"telegram_id": tg_id, "is_removed": {"$ne": True}}, {"_id": 0})
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    if agent.get("password_hash"):
        raise HTTPException(status_code=400, detail="Password already set, use login")

    pwd_hash = pwd_context.hash(body.password)
    session_id = secrets.token_urlsafe(16)
    await db.support_agents.update_one(
        {"telegram_id": tg_id},
        {"$set": {
            "password_hash": pwd_hash,
            "session_id": session_id,
            "last_login_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    token = _make_support_jwt(tg_id, session_id)
    return {"support_token": token, "agent": {
        "telegram_id": tg_id,
        "display_name": agent.get("display_name"),
        "avatar_url": agent.get("avatar_url"),
    }}


@support_agent_router.post("/auth/login")
async def agent_login(body: AgentExchangeBody):
    """Login with password. Login session consumed; returns support JWT."""
    tg_id = await _consume_login_session(body.login_session)
    agent = await db.support_agents.find_one({"telegram_id": tg_id, "is_removed": {"$ne": True}}, {"_id": 0})
    if not agent or not agent.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not pwd_context.verify(body.password, agent["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Rotate session_id → invalidates previous support_jwt
    session_id = secrets.token_urlsafe(16)
    await db.support_agents.update_one(
        {"telegram_id": tg_id},
        {"$set": {"session_id": session_id, "last_login_at": datetime.now(timezone.utc).isoformat()}},
    )
    token = _make_support_jwt(tg_id, session_id)
    return {"support_token": token, "agent": {
        "telegram_id": tg_id,
        "display_name": agent.get("display_name"),
        "avatar_url": agent.get("avatar_url"),
    }}


# ==================== AGENT ENDPOINTS ====================

@support_agent_router.get("/whoami")
async def agent_whoami(agent=Depends(require_support_agent)):
    """Return agent info (used by frontend on hidden page load)."""
    tg_id = agent.get("telegram_chat_id") or agent.get("telegram_id")
    agent_doc = await _get_agent_by_tg(str(tg_id)) if tg_id else None
    # Strip sensitive fields
    if agent_doc:
        agent_doc = {k: v for k, v in agent_doc.items() if k not in ("password_hash", "session_id")}
    is_admin = agent.get("is_admin", False)
    return {
        "telegram_id": str(tg_id) if tg_id else None,
        "is_admin": is_admin,
        "agent": agent_doc,
        "user_id": agent.get("id"),
    }


@support_agent_router.get("/chats")
async def agent_list_chats(status: str = "new", agent=Depends(require_support_agent)):
    """List chats by status (new|active|archived)."""
    if status not in ("new", "active", "archived", "bot"):
        raise HTTPException(status_code=400, detail="Invalid status")

    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    query: Dict[str, Any] = {"status": status}
    if status == "active":
        # Active means assigned to this agent
        if not agent.get("is_admin"):
            query["agent_tg_id"] = tg_id

    chats = await db.support_chats.find(query, {"_id": 0}).sort("created_at", 1 if status == "new" else -1).to_list(500)
    return {"chats": chats}


@support_agent_router.post("/chat/{chat_id}/claim")
async def agent_claim_chat(chat_id: str, agent=Depends(require_support_agent)):
    """Atomically claim a chat (race-safe)."""
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    if not tg_id:
        raise HTTPException(status_code=400, detail="No Telegram ID linked to your account")

    agent_doc = await _get_agent_by_tg(tg_id)
    if not agent_doc:
        raise HTTPException(status_code=403, detail="You are not registered as agent")

    # Check max active chats
    active_count = await db.support_chats.count_documents({"agent_tg_id": tg_id, "status": "active"})
    if active_count >= MAX_AGENT_ACTIVE_CHATS:
        raise HTTPException(status_code=400, detail=f"Достигнут лимит {MAX_AGENT_ACTIVE_CHATS} активных чатов")

    now = datetime.now(timezone.utc)
    # Atomic claim
    result = await db.support_chats.find_one_and_update(
        {"id": chat_id, "status": {"$in": ["new", "bot"]}, "agent_id": None},
        {"$set": {
            "status": "active",
            "mode": "human",
            "agent_id": agent_doc.get("id") or tg_id,
            "agent_tg_id": tg_id,
            "agent_name": agent_doc.get("display_name", "Agent"),
            "claimed_at": now.isoformat(),
            "last_activity": now.isoformat(),
        }},
        return_document=True,
    )
    if not result:
        raise HTTPException(status_code=409, detail="Чат уже занят другим агентом")
    # Strip MongoDB ObjectId so response is JSON-serializable
    result.pop("_id", None)

    # Compute first response time (sec)
    if result.get("first_msg_at"):
        try:
            first_dt = datetime.fromisoformat(str(result["first_msg_at"]).replace("Z", "+00:00"))
            if first_dt.tzinfo is None:
                first_dt = first_dt.replace(tzinfo=timezone.utc)
            response_seconds = (now - first_dt).total_seconds()
            await db.support_agents.update_one(
                {"telegram_id": tg_id},
                {"$inc": {"response_time_sum": response_seconds, "response_time_count": 1}},
            )
        except Exception:
            pass

    # System message
    agent_name = agent_doc.get("display_name", "Agent")
    sys_msg = _system_msg(chat_id, "agent_joined", f"Агент {agent_name} подключился к чату", {"agent_name": agent_name})
    await db.support_messages.insert_one(sys_msg.copy())

    # Notify user via WS
    await ws_manager.send_to_user(result["user_id"], {"type": "agent_joined", "chat_id": chat_id, "agent_name": agent_name, "message": sys_msg})
    # Notify other agents to remove from "new"
    await ws_manager.broadcast_to_all_agents({"type": "chat_claimed", "chat_id": chat_id, "by": tg_id})

    # Telegram notify user if offline
    if not ws_manager.is_user_online(result["user_id"]):
        user_doc = await db.users.find_one({"id": result["user_id"]}, {"_id": 0})
        if user_doc:
            await _notify_telegram(user_doc, f"💬 Агент {agent_name} подключился к вашему чату поддержки!")

    return {"status": "claimed", "chat": {**result, "agent_name": agent_name}}


@support_agent_router.post("/chat/{chat_id}/message")
async def agent_send_message(chat_id: str, data: SendMessageRequest, agent=Depends(require_support_agent)):
    """Agent sends message."""
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat["status"] == "archived":
        raise HTTPException(status_code=400, detail="Чат завершён")
    if chat.get("agent_tg_id") and chat["agent_tg_id"] != tg_id and not agent.get("is_admin"):
        raise HTTPException(status_code=403, detail="Этот чат ведёт другой агент")

    agent_doc = await _get_agent_by_tg(tg_id) or {}
    now = datetime.now(timezone.utc)

    # Agent composes in Russian. When a target language is chosen (and it is
    # not Russian), translate before storing so the USER receives the message
    # in their language, while the agent still sees the original Russian.
    original_content = data.content[:2000]
    outgoing_content = original_content
    msg_lang = "ru"
    translations = {}
    tgt = (data.target_lang or "").strip().lower()
    if tgt and tgt in SUPPORT_LANGS and tgt != "ru":
        from translation_service import translate_text as _translate
        try:
            translated = await _translate(original_content, tgt, source_lang="ru")
            if translated:
                outgoing_content = translated
                msg_lang = tgt
                translations = {"ru": original_content, tgt: translated}
        except Exception as e:
            logger.warning(f"support agent send translation failed: {e}")

    msg = {
        "id": str(uuid.uuid4()),
        "chat_id": chat_id,
        "sender_type": "agent",
        "sender_id": tg_id,
        "sender_name": agent_doc.get("display_name", "Agent"),
        "content": outgoing_content,
        "original_content": original_content if translations else None,
        "lang": msg_lang,
        "translations": translations,
        "image_url": None,
        "created_at": now.isoformat(),
    }
    await db.support_messages.insert_one(msg.copy())
    await db.support_chats.update_one({"id": chat_id}, {"$set": {"last_activity": now.isoformat()}, "$inc": {"messages_count": 1, "unread_for_user": 1}})

    # Notify user
    await ws_manager.send_to_user(chat["user_id"], {"type": "new_message", "chat_id": chat_id, "message": msg})
    # Notify OTHER agents (broadcast for shared awareness, e.g. unread counts).
    # We intentionally do NOT echo back to the sending agent — the REST
    # response already adds the message to their UI, and a WS echo causes
    # occasional double-render artefacts on slow networks.
    for other_tg in ws_manager.online_agents():
        if other_tg != tg_id:
            await ws_manager.send_to_agent(other_tg, {"type": "new_message", "chat_id": chat_id, "message": msg})

    # Telegram notify user ALWAYS on agent reply — even when their WebApp is
    # open, the notification is what makes them re-open the bot in the first
    # place. WebSocket delivers the message live in the mini-app; the Telegram
    # push ensures the user sees the notification even after they close it.
    user_doc = await db.users.find_one({"id": chat["user_id"]}, {"_id": 0})
    if user_doc:
        try:
            _text, _kb = await _support_reply_markup_for_user(chat["user_id"])
        except Exception as e:
            logger.debug(f"support reply markup build failed: {e}")
            _text, _kb = f"💬 Агент {agent_doc.get('display_name', 'Agent')} ответил вам в чате поддержки!", None
        await _notify_telegram(user_doc, _text, reply_markup=_kb)

    return {"message": msg}


@support_agent_router.post("/chat/{chat_id}/upload")
async def agent_upload_image(chat_id: str, file: UploadFile = File(...), agent=Depends(require_support_agent)):
    """Agent uploads image."""
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat["status"] == "archived":
        raise HTTPException(status_code=400, detail="Чат завершён")
    if chat.get("agent_tg_id") and chat["agent_tg_id"] != tg_id and not agent.get("is_admin"):
        raise HTTPException(status_code=403, detail="Forbidden")
    agent_doc = await _get_agent_by_tg(tg_id) or {}
    return await _handle_upload(chat_id, file, sender_type="agent", sender_id=tg_id, sender_name=agent_doc.get("display_name", "Agent"))


@support_agent_router.post("/chat/{chat_id}/close")
async def agent_close_chat(chat_id: str, agent=Depends(require_support_agent)):
    """Close chat → archived."""
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat["status"] == "archived":
        return {"status": "already_archived"}
    if chat.get("agent_tg_id") and chat["agent_tg_id"] != tg_id and not agent.get("is_admin"):
        raise HTTPException(status_code=403, detail="Forbidden")

    now = datetime.now(timezone.utc)
    # Compute chat duration
    duration_sec = 0
    if chat.get("claimed_at"):
        try:
            claimed_dt = datetime.fromisoformat(str(chat["claimed_at"]).replace("Z", "+00:00"))
            if claimed_dt.tzinfo is None:
                claimed_dt = claimed_dt.replace(tzinfo=timezone.utc)
            duration_sec = (now - claimed_dt).total_seconds()
        except Exception:
            pass

    await db.support_chats.update_one(
        {"id": chat_id},
        {"$set": {"status": "archived", "closed_at": now.isoformat(), "unread_for_user": 0, "unread_for_agent": 0}},
    )

    # Increment agent stats
    if chat.get("agent_tg_id"):
        await db.support_agents.update_one(
            {"telegram_id": chat["agent_tg_id"]},
            {"$inc": {"total_chats_closed": 1, "duration_sum": duration_sec, "duration_count": 1}},
        )

    # System message
    sys_msg = _system_msg(chat_id, "chat_closed", "Чат завершён. Пожалуйста, оцените работу агента.")
    await db.support_messages.insert_one(sys_msg.copy())

    # Notify
    await ws_manager.send_to_user(chat["user_id"], {"type": "chat_closed", "chat_id": chat_id, "message": sys_msg})
    await ws_manager.broadcast_to_all_agents({"type": "chat_closed", "chat_id": chat_id})

    return {"status": "closed"}


@support_agent_router.get("/user-info/{user_id}")
async def agent_get_user_info(user_id: str, agent=Depends(require_support_agent)):
    """Get full user information (with access logging)."""
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")

    user = await db.users.find_one({"id": user_id}, {"_id": 0, "hashed_password": 0, "two_factor_secret": 0, "backup_codes": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    # Log access
    await db.support_access_log.insert_one({
        "id": str(uuid.uuid4()),
        "agent_tg_id": tg_id,
        "agent_id": agent.get("id"),
        "viewed_user_id": user_id,
        "viewed_user_email": user.get("email"),
        "action": "info_view",
        "viewed_at": datetime.now(timezone.utc).isoformat(),
    })

    # Get businesses
    businesses = await db.businesses.find(
        {"$or": nz_or([{"owner": user_id}, {"owner": user.get("email")}, {"owner_wallet": user.get("wallet_address")}])},
        {"_id": 0, "id": 1, "business_type": 1, "level": 1, "durability": 1, "is_active": 1},
    ).to_list(200)

    # Get transactions
    transactions = await db.transactions.find(
        {"$or": nz_or([{"user_id": user_id}, {"user_wallet": user.get("wallet_address")}])},
        {"_id": 0},
    ).sort("created_at", -1).limit(50).to_list(50)

    return {
        "user": {
            "id": user.get("id"),
            "email": user.get("email"),
            "username": user.get("username"),
            "display_name": user.get("display_name"),
            "balance_ton": user.get("balance_ton", 0),
            "created_at": user.get("created_at"),
            "wallet_address": user.get("wallet_address"),
            "resources": user.get("resources", {}),
        },
        "businesses": businesses,
        "transactions": transactions,
    }


@support_agent_router.get("/operation/{op_id}")
async def agent_get_operation(op_id: str, agent=Depends(require_support_agent)):
    """Get operation/transaction details by id."""
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    tx = await db.transactions.find_one({"id": op_id}, {"_id": 0})
    if not tx:
        raise HTTPException(status_code=404, detail="Операция не найдена")
    await db.support_access_log.insert_one({
        "id": str(uuid.uuid4()),
        "agent_tg_id": tg_id,
        "agent_id": agent.get("id"),
        "viewed_user_id": tx.get("user_id"),
        "action": "operation_view",
        "operation_id": op_id,
        "viewed_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"operation": tx}


# ─────────────────────── Support «Изъятые» (seized) ───────────────────────
# Full parity with the admin «Кредиты → Изъятые» panel for support staff.

@support_agent_router.get("/seized")
async def agent_list_seized(agent=Depends(require_support_agent)):
    from core.seizure import list_seized
    rows = await list_seized(db)
    return {"seized": rows, "count": len(rows)}


@support_agent_router.post("/seized/{listing_id}/price")
async def agent_set_seized_price(listing_id: str, data: dict, agent=Depends(require_support_agent)):
    from core.seizure import set_seized_price
    res = await set_seized_price(db, listing_id, float(data.get("price", 0)))
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("reason", "error"))
    await db.support_access_log.insert_one({
        "id": str(uuid.uuid4()), "agent_id": agent.get("id"),
        "action": "seized_price_edit", "listing_id": listing_id,
        "new_price": res.get("price"), "viewed_at": datetime.now(timezone.utc).isoformat(),
    })
    return res


@support_agent_router.post("/seized/{listing_id}/return")
async def agent_return_seized(listing_id: str, agent=Depends(require_support_agent)):
    from core.seizure import return_seized
    res = await return_seized(db, listing_id)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("reason", "error"))
    await db.support_access_log.insert_one({
        "id": str(uuid.uuid4()), "agent_id": agent.get("id"),
        "action": "seized_return", "listing_id": listing_id,
        "viewed_at": datetime.now(timezone.utc).isoformat(),
    })
    return res




@support_agent_router.post("/chat/{chat_id}/mark-read")
async def agent_mark_read(chat_id: str, agent=Depends(require_support_agent)):
    """Reset unread_for_agent counter."""
    res = await db.support_chats.update_one({"id": chat_id}, {"$set": {"unread_for_agent": 0}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Chat not found")
    return {"status": "ok"}


@support_agent_router.get("/chat/{chat_id}")
async def agent_get_chat(chat_id: str, agent=Depends(require_support_agent)):
    """View full chat (any status)."""
    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    # Attach the user's project language so the agent panel can pre-select the
    # send-translation target automatically.
    user_doc = await db.users.find_one({"id": chat.get("user_id")}, {"_id": 0, "language": 1})
    chat["user_language"] = chat.get("user_lang") or (user_doc or {}).get("language") or "en"
    msgs = await db.support_messages.find({"chat_id": chat_id}, {"_id": 0}).sort("created_at", 1).to_list(2000)
    return {"chat": chat, "messages": msgs}


@support_agent_router.get("/chat/{chat_id}/willy/draft")
async def agent_willy_draft(chat_id: str, n: int = 0, agent=Depends(require_support_agent)):
    """Willy GRAM's draft for the agent (Russian): the best answer of the base with the player's numbers.
    n=1,2… — «Другой ответ»."""
    from willy import core as _willy
    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    return await _willy.draft(db, chat, max(0, int(n)))


@support_agent_router.post("/chat/{chat_id}/willy/return")
async def agent_willy_return(chat_id: str, agent=Depends(require_support_agent)):
    """«Вернуть Willy GRAM»: the question is solved, the chat goes back to the assistant."""
    from willy import core as _willy
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        raise HTTPException(status_code=404, detail="Чат не найден")
    if chat.get("agent_tg_id") and chat["agent_tg_id"] != tg_id and not agent.get("is_admin"):
        raise HTTPException(status_code=403, detail="Этот чат ведёт другой агент")
    agent_doc = await _get_agent_by_tg(tg_id) or {}
    msg = await _willy.return_to_willy(db, chat, agent_doc.get("display_name") or "Агент")
    if msg is None:
        raise HTTPException(status_code=400, detail="Чат уже закрыт или у Willy GRAM")
    return {"status": "returned"}


@support_agent_router.post("/message/{message_id}/willy-learn")
async def agent_willy_learn(message_id: str, agent=Depends(require_support_agent)):
    """«Мой ответ — в базу»: the agent's answer goes to the answer base «На проверке» (the admin switches it on)."""
    from willy import core as _willy
    m = await db.support_messages.find_one({"id": message_id, "sender_type": "agent"}, {"_id": 0})
    if not m:
        raise HTTPException(status_code=404, detail="Сообщение не найдено")
    if m.get("learned"):
        return {"ok": True, "id": m["learned"], "already": True}
    tg_id = str(agent.get("telegram_chat_id") or agent.get("telegram_id") or "")
    agent_doc = await _get_agent_by_tg(tg_id) or {}
    return await _willy.learn(db, m, agent_doc.get("display_name") or "Агент")


@support_agent_router.post("/message/{message_id}/translate")
async def agent_translate_message(message_id: str, data: TranslateMessageRequest, agent=Depends(require_support_agent)):
    """Translate a support message into `target_lang` (default Russian).

    Translations are cached ON the message document (translations.<lang>) and
    shared across agents, so repeat requests for the same language never hit
    the translation provider again."""
    target = (data.target_lang or "ru").strip().lower()
    if target not in SUPPORT_LANGS:
        raise HTTPException(status_code=400, detail="Unsupported target language")

    msg = await db.support_messages.find_one({"id": message_id}, {"_id": 0})
    if not msg:
        raise HTTPException(status_code=404, detail="Сообщение не найдено")

    # Nothing to translate if the message is already in the target language.
    if (msg.get("lang") or "") == target:
        return {"message_id": message_id, "target_lang": target,
                "translation": msg.get("content", ""), "cached": True}

    cached = (msg.get("translations") or {}).get(target)
    if cached:
        return {"message_id": message_id, "target_lang": target,
                "translation": cached, "cached": True}

    from translation_service import translate_text as _translate
    translated = await _translate(msg.get("content", ""), target, source_lang="auto")
    await db.support_messages.update_one(
        {"id": message_id},
        {"$set": {f"translations.{target}": translated}},
    )
    return {"message_id": message_id, "target_lang": target,
            "translation": translated, "cached": False}


# ==================== ADMIN ENDPOINTS ====================

@support_admin_router.get("/agents")
async def admin_list_agents(admin=Depends(get_admin_user_dep)):
    """List agents with metrics."""
    agents = await db.support_agents.find({"is_removed": {"$ne": True}}, {"_id": 0}).to_list(200)
    enriched = []
    online_agents = ws_manager.online_agents()
    for ag in agents:
        tg_id = ag.get("telegram_id")
        active_count = await db.support_chats.count_documents({"agent_tg_id": tg_id, "status": "active"})
        rating_sum = ag.get("rating_sum", 0)
        rating_count = ag.get("rating_count", 0)
        avg_rating = round(rating_sum / rating_count, 2) if rating_count > 0 else 0
        resp_sum = ag.get("response_time_sum", 0)
        resp_count = ag.get("response_time_count", 0)
        avg_response = round(resp_sum / resp_count, 1) if resp_count > 0 else None
        dur_sum = ag.get("duration_sum", 0)
        dur_count = ag.get("duration_count", 0)
        avg_duration = round(dur_sum / dur_count, 1) if dur_count > 0 else None

        is_online = tg_id in online_agents
        status = "offline"
        if is_online:
            status = "busy" if active_count >= MAX_AGENT_ACTIVE_CHATS else "online"

        enriched.append({
            **ag,
            "active_chats": active_count,
            "max_chats": MAX_AGENT_ACTIVE_CHATS,
            "avg_rating": avg_rating,
            "rating_count": rating_count,
            "rating_dist": ag.get("rating_dist", {}),
            "total_chats_closed": ag.get("total_chats_closed", 0),
            "avg_response_seconds": avg_response,
            "avg_duration_seconds": avg_duration,
            "status": status,
        })
    return {"agents": enriched}


@support_admin_router.post("/agents")
async def admin_add_agent(data: AddAgentRequest, admin=Depends(get_admin_user_dep)):
    """Add agent by telegram_id."""
    existing = await db.support_agents.find_one({"telegram_id": str(data.telegram_id)})
    if existing:
        # Reactivate if removed
        if existing.get("is_removed"):
            await db.support_agents.update_one(
                {"telegram_id": str(data.telegram_id)},
                {"$set": {"is_removed": False, "display_name": data.display_name, "avatar_url": data.avatar_url,
                          **({"hours": _hours_doc(data.hours)} if data.hours else {})}},
            )
            return {"status": "reactivated"}
        raise HTTPException(status_code=400, detail="Agent already exists")

    agent = {
        "id": str(uuid.uuid4()),
        "telegram_id": str(data.telegram_id),
        "display_name": data.display_name,
        "avatar_url": data.avatar_url,
        **({"hours": _hours_doc(data.hours)} if data.hours else {}),
        "is_removed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "rating_sum": 0,
        "rating_count": 0,
        "rating_dist": {},
        "total_chats_closed": 0,
        "response_time_sum": 0,
        "response_time_count": 0,
        "duration_sum": 0,
        "duration_count": 0,
    }
    await db.support_agents.insert_one(agent.copy())
    return {"status": "created", "agent": agent}


@support_admin_router.patch("/agents/{agent_id}")
async def admin_update_agent(agent_id: str, data: UpdateAgentRequest, admin=Depends(get_admin_user_dep)):
    """Update agent name/avatar."""
    update_fields = {}
    if data.display_name is not None:
        update_fields["display_name"] = data.display_name
    if data.avatar_url is not None:
        update_fields["avatar_url"] = data.avatar_url
    if data.hours is not None:
        update_fields["hours"] = _hours_doc(data.hours)
    if not update_fields:
        return {"status": "noop"}
    result = await db.support_agents.update_one({"id": agent_id}, {"$set": update_fields})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Agent not found")
    return {"status": "updated"}


@support_admin_router.delete("/agents/{agent_id}")
async def admin_remove_agent(agent_id: str, admin=Depends(get_admin_user_dep)):
    """Remove agent (soft-delete)."""
    result = await db.support_agents.update_one(
        {"id": agent_id},
        {"$set": {"is_removed": True}},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Agent not found")
    return {"status": "removed"}


@support_admin_router.post("/agents/{agent_id}/avatar")
async def admin_upload_agent_avatar(agent_id: str, file: UploadFile = File(...), admin=Depends(get_admin_user_dep)):
    """Upload agent avatar image."""
    ext = _resolve_image_extension(file)
    if not ext:
        raise HTTPException(
            status_code=400,
            detail="Поддерживаются только изображения (PNG / JPG / WEBP / HEIC / GIF)",
        )
    content = await file.read()
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=400, detail="Файл слишком большой (максимум 5MB)")
    import base64 as _b64
    url = f"data:{_ext_to_mime(ext)};base64,{_b64.b64encode(content).decode('ascii')}"
    await db.support_agents.update_one({"id": agent_id}, {"$set": {"avatar_url": url}})
    return {"avatar_url": url}


@support_admin_router.get("/agents/{agent_tg_id}/access-log")
async def admin_get_access_log(agent_tg_id: str, admin=Depends(get_admin_user_dep)):
    """View access log of an agent (anti-corruption)."""
    logs = await db.support_access_log.find({"agent_tg_id": agent_tg_id}, {"_id": 0}).sort("viewed_at", -1).limit(500).to_list(500)
    return {"logs": logs}


@support_admin_router.get("/agents/{agent_tg_id}/active-tickets")
async def admin_get_agent_active(agent_tg_id: str, admin=Depends(get_admin_user_dep)):
    chats = await db.support_chats.find({"agent_tg_id": agent_tg_id, "status": "active"}, {"_id": 0}).to_list(100)
    return {"chats": chats}


@support_admin_router.get("/agents/{agent_tg_id}/history")
async def admin_get_agent_history(agent_tg_id: str, admin=Depends(get_admin_user_dep)):
    chats = await db.support_chats.find({"agent_tg_id": agent_tg_id, "status": "archived"}, {"_id": 0}).sort("closed_at", -1).limit(200).to_list(200)
    return {"chats": chats}


@support_admin_router.get("/settings")
async def admin_get_settings(admin=Depends(get_admin_user_dep)):
    s = await _ensure_settings()
    return {
        "hidden_path": s.get("hidden_path", HIDDEN_PATH),
        "public_url": s.get("public_url", ""),
        "agent_site_url": s.get("agent_site_url", ""),
        "agent_site_effective": await agent_site_base(),
    }


class UpdateSupportSettingsRequest(BaseModel):
    public_url: Optional[str] = None
    agent_site_url: Optional[str] = None


@support_admin_router.patch("/settings")
async def admin_update_settings(data: UpdateSupportSettingsRequest, admin=Depends(get_admin_user_dep)):
    """Admin can pin the public origin used by the bot when building agent
    login links. Empty string clears the override and the bot falls back to
    env vars / Telegram getWebhookInfo auto-detection."""
    updates = {}
    if data.public_url is not None:
        v = data.public_url.strip().rstrip("/")
        if v and not (v.startswith("http://") or v.startswith("https://")):
            raise HTTPException(status_code=400, detail="public_url must start with http(s)://")
        updates["public_url"] = v
    if data.agent_site_url is not None:
        v = data.agent_site_url.strip().rstrip("/")
        if v and not v.startswith("https://"):
            raise HTTPException(status_code=400, detail="Ссылка для агентов должна начинаться с https://")
        if v and _is_bot_link(v):
            raise HTTPException(status_code=400, detail="Это ссылка на бота (t.me). Укажите адрес сайта, например https://gramcity.app")
        if v and v.count("?"):
            v = v.split("?", 1)[0].rstrip("/")         # the beginning of the link only (no query)
        updates["agent_site_url"] = v
    if not updates:
        return {"status": "noop"}
    await db.support_settings.update_one({"_id": "main"}, {"$set": updates}, upsert=True)
    return {"status": "updated", **updates}


# ==================== FILE SERVING ====================

@support_router.get("/files/{filename}")
async def serve_support_file(filename: str):
    """Serve support uploads (public for chat participants).

    F9 hardening: use `Path.name` (which strips all directory components) and
    verify the resolved path stays under UPLOAD_DIR to defend against symlink
    tricks and path traversal payloads. Also reject dotfiles and empty names.
    """
    # Strip any path separators / traversal segments — Path(...).name yields
    # only the final component (e.g. "../../etc/passwd" → "passwd").
    from pathlib import Path as _Path
    safe = _Path(filename).name
    if not safe or safe.startswith(".") or len(safe) > 255:
        raise HTTPException(status_code=400, detail="Invalid filename")
    upload_root = UPLOAD_DIR.resolve()
    candidate = (upload_root / safe).resolve()
    try:
        candidate.relative_to(upload_root)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(candidate))


# ==================== UPLOAD HELPER ====================

def _resolve_image_extension(file: UploadFile) -> Optional[str]:
    """Pick a safe filesystem extension for an uploaded image.

    Order: content_type (if recognised) → filename extension (lowered).
    Returns None when neither yields a supported image format.
    """
    ct = (file.content_type or "").lower().strip()
    if ct in ALLOWED_IMAGE_TYPES:
        if "png" in ct:
            return "png"
        if "webp" in ct:
            return "webp"
        if "gif" in ct:
            return "gif"
        if "heic" in ct or "heif" in ct:
            # Keep original heic extension — frontend renders via <img> which
            # works for HEIC in modern Safari; other browsers will at least
            # offer download.
            return "heic" if "heic" in ct else "heif"
        return "jpg"  # default for jpeg variants
    # Fallback: trust filename extension
    name = (file.filename or "").lower()
    for ext in ALLOWED_IMAGE_EXT:
        if name.endswith(ext):
            return ext.lstrip(".")
    return None


def _ext_to_mime(ext: str) -> str:
    """Map a normalized image extension to its MIME type for data-URIs."""
    return {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
        "gif": "image/gif",
        "heic": "image/heic",
        "heif": "image/heif",
    }.get(ext, "image/png")


def _verify_image_magic_bytes(content: bytes, ext: str) -> bool:
    """F11: verify uploaded file starts with a real image magic-number so
    content_type / filename extension can't be spoofed to smuggle a script.

    Uses stdlib byte comparisons (no extra deps). Recognises PNG, JPEG, WEBP,
    GIF, HEIC/HEIF. Returns True when the payload matches the declared ext.
    """
    if len(content) < 12:
        return False
    head = content[:12]
    # PNG: 89 50 4E 47 0D 0A 1A 0A
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ext in ("png",)
    # JPEG: FF D8 FF
    if head[:3] == b"\xff\xd8\xff":
        return ext in ("jpg", "jpeg")
    # GIF: GIF87a / GIF89a
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ext == "gif"
    # WEBP: "RIFF" .... "WEBP"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ext == "webp"
    # HEIC/HEIF: bytes 4-8 == "ftyp", 8-12 in {heic, heix, hevc, mif1, msf1, heim, heis, hevm, hevs}
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"heim", b"heis", b"hevm", b"hevs", b"heif"):
            return ext in ("heic", "heif")
    return False


async def _handle_upload(chat_id: str, file: UploadFile, sender_type: str, sender_id: str, sender_name: str = None):
    ext = _resolve_image_extension(file)
    if not ext:
        raise HTTPException(
            status_code=400,
            detail="Поддерживаются только изображения (PNG / JPG / WEBP / HEIC / GIF)",
        )
    content = await file.read()
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=400, detail="Файл слишком большой (максимум 5MB)")
    # F11: magic-byte verification — reject if content doesn't match declared type.
    if not _verify_image_magic_bytes(content, ext):
        raise HTTPException(
            status_code=400,
            detail="Файл повреждён или не является изображением (проверка сигнатуры)",
        )
    import base64 as _b64
    url = f"data:{_ext_to_mime(ext)};base64,{_b64.b64encode(content).decode('ascii')}"
    now = datetime.now(timezone.utc)

    if not sender_name:
        if sender_type == "user":
            u = await db.users.find_one({"id": sender_id}, {"_id": 0, "username": 1, "display_name": 1})
            sender_name = (u.get("username") or u.get("display_name") or "User") if u else "User"
        else:
            a = await _get_agent_by_tg(sender_id)
            sender_name = (a.get("display_name") if a else "Agent")

    msg = {
        "id": str(uuid.uuid4()),
        "chat_id": chat_id,
        "sender_type": sender_type,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "content": "",
        "image_url": url,
        "created_at": now.isoformat(),
    }
    await db.support_messages.insert_one(msg.copy())
    upload_update = {"$set": {"last_activity": now.isoformat()}, "$inc": {"messages_count": 1}}
    if sender_type == "user":
        upload_update["$set"]["user_last_activity"] = now.isoformat()
        upload_update["$inc"]["unread_for_agent"] = 1
    else:
        upload_update["$inc"]["unread_for_user"] = 1
    await db.support_chats.update_one({"id": chat_id}, upload_update)

    chat = await db.support_chats.find_one({"id": chat_id}, {"_id": 0})
    if chat:
        if sender_type == "user" and chat.get("agent_tg_id"):
            await ws_manager.send_to_agent(chat["agent_tg_id"], {"type": "new_message", "chat_id": chat_id, "message": msg})
        elif sender_type == "agent":
            await ws_manager.send_to_user(chat["user_id"], {"type": "new_message", "chat_id": chat_id, "message": msg})

    return {"message": msg}


# ==================== WEBSOCKET ENDPOINTS ====================

async def _ws_authenticate(token: str) -> Optional[dict]:
    """Decode JWT and return user-like dict.

    Accepts BOTH main project JWT (regular users + admin) and support agent JWT.
    For agent JWT, returns a dict with `_is_agent_only` marker and telegram_chat_id.
    """
    import jwt  # PyJWT (python-jose removed: unpatched CVE)
    from jwt import PyJWTError as JWTError
    from security_middleware import get_or_generate_jwt_secret
    secret = get_or_generate_jwt_secret()
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"], options={"verify_aud": False})
        # Support-agent JWT path
        if payload.get("aud") == "support_agent" and payload.get("agent_tg_id"):
            tg_id = str(payload["agent_tg_id"])
            agent_doc = await db.support_agents.find_one({"telegram_id": tg_id, "is_removed": {"$ne": True}}, {"_id": 0})
            if not agent_doc:
                return None
            if agent_doc.get("session_id") and payload.get("sid") and agent_doc["session_id"] != payload["sid"]:
                return None
            return {
                "id": agent_doc.get("id"),
                "telegram_chat_id": tg_id,
                "telegram_id": tg_id,
                "is_admin": False,
                "_is_agent_only": True,
            }
        # Main project JWT path (regular users) — a LOGIN token only (not 2FA pre-auth / biometry tokens)
        from core.auth_tokens import is_access_payload, find_user_by_sub
        if not is_access_payload(payload):
            return None
        return await find_user_by_sub(db, payload.get("sub"), {"_id": 0})
    except JWTError:
        return None


async def support_user_ws_handler(websocket: WebSocket, token: str, pre_accepted: bool = False):
    """User WebSocket: receives messages in real time."""
    from security.ws_rate_limit import check_ws_msg_rate, reset_ws_rate

    user = await _ws_authenticate(token)
    if not user:
        await websocket.close(code=4001)
        return
    user_id = user.get("id")
    await ws_manager.connect_user(websocket, user_id, accept=not pre_accepted)
    try:
        while True:
            data = await websocket.receive_json()
            # F36: per-user message rate-limit.
            if not check_ws_msg_rate(f"support_user:{user_id}"):
                try:
                    await websocket.send_json({"type": "error", "code": "rate_limited"})
                except Exception:
                    pass
                continue
            if data.get("action") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect_user(websocket, user_id)
        reset_ws_rate(f"support_user:{user_id}")
    except Exception:
        ws_manager.disconnect_user(websocket, user_id)
        reset_ws_rate(f"support_user:{user_id}")


async def support_agent_ws_handler(websocket: WebSocket, token: str, pre_accepted: bool = False):
    """Agent WebSocket."""
    from security.ws_rate_limit import check_ws_msg_rate, reset_ws_rate

    user = await _ws_authenticate(token)
    if not user:
        await websocket.close(code=4001)
        return
    if not await _is_user_agent_or_admin(user):
        await websocket.close(code=4003)
        return
    tg_id = str(user.get("telegram_chat_id") or user.get("telegram_id") or user.get("id"))
    await ws_manager.connect_agent(websocket, tg_id, accept=not pre_accepted)
    try:
        while True:
            data = await websocket.receive_json()
            # F36: per-agent message rate-limit.
            if not check_ws_msg_rate(f"support_agent:{tg_id}"):
                try:
                    await websocket.send_json({"type": "error", "code": "rate_limited"})
                except Exception:
                    pass
                continue
            if data.get("action") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        ws_manager.disconnect_agent(websocket, tg_id)
        reset_ws_rate(f"support_agent:{tg_id}")
    except Exception:
        ws_manager.disconnect_agent(websocket, tg_id)
        reset_ws_rate(f"support_agent:{tg_id}")


# ==================== BACKGROUND TASK: AUTO-RECLAIM INACTIVE ====================

async def auto_reclaim_inactive_chats():
    """If an agent is inactive on a claimed chat for AGENT_INACTIVITY_MINUTES, return chat to 'new'."""
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=AGENT_INACTIVITY_MINUTES)
        cutoff_iso = cutoff.isoformat()
        chats = await db.support_chats.find(
            {"status": "active", "last_activity": {"$lt": cutoff_iso}},
            {"_id": 0},
        ).to_list(100)
        for chat in chats:
            await db.support_chats.update_one(
                {"id": chat["id"]},
                {"$set": {"status": "new", "agent_id": None, "agent_tg_id": None, "agent_name": None, "claimed_at": None}},
            )
            sys = _system_msg(chat["id"], "agent_timeout", "Агент неактивен — чат возвращён в очередь")
            await db.support_messages.insert_one(sys.copy())
            await ws_manager.send_to_user(chat["user_id"], {"type": "agent_left", "chat_id": chat["id"]})
            await ws_manager.broadcast_to_all_agents({"type": "new_chat", "chat": {**chat, "status": "new"}})
            logger.info(f"Auto-reclaimed inactive chat {chat['id']}")
    except Exception as e:
        logger.error(f"auto_reclaim_inactive_chats error: {e}")


async def auto_close_user_inactive_chats():
    """NOT SCHEDULED any more (server.py): support chats stay open until the agent or the user closes them.
    Kept for reference. Auto-close any active chat where the USER has not sent a message for
    USER_INACTIVITY_MINUTES. Inactivity is measured on the per-user field
    `user_last_activity` so an agent talking to themselves does NOT keep the
    chat open."""
    try:
        now = datetime.now(timezone.utc)
        cutoff_iso = (now - timedelta(minutes=USER_INACTIVITY_MINUTES)).isoformat()
        # Chats where the user hasn't been active long enough. We also accept
        # chats missing the field (legacy rows) and fall back to claimed_at /
        # created_at so they don't linger forever.
        chats = await db.support_chats.find(
            {
                "status": "active",
                "$or": [
                    {"user_last_activity": {"$lt": cutoff_iso}},
                    {"user_last_activity": {"$exists": False}, "last_activity": {"$lt": cutoff_iso}},
                ],
            },
            {"_id": 0},
        ).to_list(200)
        for chat in chats:
            duration_sec = 0
            if chat.get("claimed_at"):
                try:
                    claimed_dt = datetime.fromisoformat(str(chat["claimed_at"]).replace("Z", "+00:00"))
                    if claimed_dt.tzinfo is None:
                        claimed_dt = claimed_dt.replace(tzinfo=timezone.utc)
                    duration_sec = (now - claimed_dt).total_seconds()
                except Exception:
                    pass
            await db.support_chats.update_one(
                {"id": chat["id"]},
                {"$set": {
                    "status": "archived",
                    "closed_at": now.isoformat(),
                    "auto_closed_reason": "user_inactivity",
                    "unread_for_user": 0,
                    "unread_for_agent": 0,
                }},
            )
            if chat.get("agent_tg_id"):
                await db.support_agents.update_one(
                    {"telegram_id": chat["agent_tg_id"]},
                    {"$inc": {"total_chats_closed": 1, "duration_sum": duration_sec, "duration_count": 1}},
                )
            sys_msg = _system_msg(
                chat["id"],
                "user_timeout",
                f"Чат автоматически завершён: пользователь не активен более {USER_INACTIVITY_MINUTES} минут.",
            )
            await db.support_messages.insert_one(sys_msg.copy())
            await ws_manager.send_to_user(chat["user_id"], {"type": "chat_closed", "chat_id": chat["id"], "message": sys_msg})
            await ws_manager.broadcast_to_all_agents({"type": "chat_closed", "chat_id": chat["id"]})
            logger.info(f"Auto-closed user-inactive chat {chat['id']} (inactive > {USER_INACTIVITY_MINUTES}m)")
    except Exception as e:
        logger.error(f"auto_close_user_inactive_chats error: {e}")


async def cleanup_empty_chats():
    """P1.5: Delete any support chat that was created but never received a
    first user message (an "empty" chat). With the new flow the chat is only
    created when the user sends their first message, so going forward these
    should not appear — this routine removes any legacy/empty chats and their
    orphaned messages. Runs on startup."""
    try:
        empty = await db.support_chats.find(
            {
                "$or": [
                    {"first_msg_at": None},
                    {"first_msg_at": {"$exists": False}},
                ],
                # never had a user message
                "$and": [
                    {"$or": [{"messages_count": {"$lte": 0}}, {"messages_count": {"$exists": False}}]},
                ],
            },
            {"_id": 0, "id": 1},
        ).to_list(1000)
        if not empty:
            return 0
        ids = [c["id"] for c in empty if c.get("id")]
        if not ids:
            return 0
        await db.support_messages.delete_many({"chat_id": {"$in": ids}})
        res = await db.support_chats.delete_many({"id": {"$in": ids}})
        logger.info(f"cleanup_empty_chats: removed {res.deleted_count} empty support chats")
        return res.deleted_count
    except Exception as e:
        logger.error(f"cleanup_empty_chats error: {e}")
        return 0
