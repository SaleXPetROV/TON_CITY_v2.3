"""Approved withdrawals in the game's Telegram chat (owner, 6 Dec 2026).

The moment a withdrawal is paid out (withdrawals.approve — the admin panel, the bot's admin buttons, the auto-payout
and the instant bank payout all go through it) the bot posts it to the chat: the player's name and the wallet address
half hidden, the amount, no transaction link (the explorer would show the whole address).

Settings: game_settings.telegram_settings.withdraw_feed = {on, chat, lang}; by default on, in the community chat of
TELEGRAM_CHAT_URL (@gramcity_chat), in Russian. The bot must be a member of that chat allowed to post.
    GET  /api/admin/withdraw-feed        the settings
    PUT  /api/admin/withdraw-feed        {on, chat, lang}
    POST /api/admin/withdraw-feed/test   a sample post into the chat
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException

logger = logging.getLogger(__name__)

TITLE = {"en": "Withdrawal approved", "ru": "Вывод одобрен", "es": "Retiro aprobado", "zh": "提现已批准",
         "fr": "Retrait approuvé", "de": "Auszahlung genehmigt", "ja": "出金が承認されました", "ko": "출금 승인",
         "id": "Penarikan disetujui"}
LANGS = tuple(TITLE)
TEMPLATE = "✅ <b>{title}</b>\n👤 {name}\n💰 {amount} GRAM\n👛 <code>{addr}</code>"
GAP = 3.5                     # seconds between two posts (a group takes about 20 messages a minute from a bot)
_feed: Dict[str, Any] = {}    # {"loop", "queue", "task"} — one worker per event loop
FIELDS = ("user_username", "username", "net_amount", "amount_ton", "payout_address", "to_address_display",
          "user_wallet")


def mask_name(name: Any) -> str:
    """The first half of the name, the rest hidden: «Sanya» → «San**», «@kirill_ton» → «kiri******»."""
    n = str(name or "").strip().lstrip("@") or "—"
    keep = (len(n) + 1) // 2
    return n[:keep] + "*" * (len(n) - keep)


def mask_address(addr: Any) -> str:
    """Half of the wallet address hidden: a quarter at each end stays — «UQAbCdEfGh12…uVwXyZ123456»."""
    a = str(addr or "").strip()
    if len(a) < 8:
        return "•••"
    q = len(a) // 4
    return f"{a[:q]}…{a[-q:]}"


def default_chat() -> str:
    """The community chat of the game (TELEGRAM_CHAT_URL, t.me/gramcity_chat) as @username."""
    url = os.environ.get("TELEGRAM_CHAT_URL", "https://t.me/gramcity_chat")
    m = re.search(r"t\.me/([A-Za-z0-9_]{4,})/?$", url)
    return f"@{m.group(1)}" if m else ""


def _clean_chat(raw: Any) -> str:
    """@username, a t.me/<username> link or a numeric chat id (-100…) → what sendMessage takes; "" if not valid."""
    s = str(raw or "").strip()
    m = re.fullmatch(r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]{4,})/?", s)
    if m:
        return f"@{m.group(1)}"
    if re.fullmatch(r"@[A-Za-z0-9_]{4,}", s) or re.fullmatch(r"-?\d{5,}", s):
        return s
    return ""


def _lang(v: Any) -> str:
    return v if v in LANGS else "ru"


async def get_settings(db) -> Dict[str, Any]:
    """{on, chat, lang}: `chat` is what the admin stored ("" = the game chat, default_chat())."""
    doc = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0, "withdraw_feed": 1}) or {}
    f = doc.get("withdraw_feed") or {}
    return {"on": f.get("on", True) is not False, "chat": f.get("chat") or "", "lang": _lang(f.get("lang"))}


def feed_text(tx: Dict[str, Any], lang: str, address: str = "") -> str:
    amount = float(tx.get("net_amount") or tx.get("amount_ton") or 0)
    return TEMPLATE.format(
        title=TITLE[_lang(lang)],
        name=html.escape(mask_name(tx.get("user_username") or tx.get("username"))),
        amount=f"{amount:,.4f}".rstrip("0").rstrip(".").replace(",", " "),
        addr=html.escape(mask_address(address)))


async def post(db, tx: Dict[str, Any], settings: Optional[Dict[str, Any]] = None) -> bool:
    """Post one approved withdrawal into the chat. False (logged) when off, not set up, or Telegram refused."""
    cfg = settings or await get_settings(db)
    chat = cfg["chat"] or default_chat()
    if not cfg["on"] or not chat:
        return False
    from telegram_bot import _to_friendly_address_static, get_telegram_bot
    bot = get_telegram_bot()
    if not bot:
        return False
    raw = tx.get("payout_address") or tx.get("user_wallet")      # where the TON went (withdrawals.approve)
    addr = tx.get("to_address_display") or (_to_friendly_address_static(raw) if raw else "")   # UQ…, as players know it
    ok = await bot.send_message(chat, feed_text(tx, cfg["lang"], addr))
    if not ok:
        logger.warning(f"withdraw feed: not posted to {chat} (is the bot a member allowed to post?)")
    return bool(ok)


async def _worker(db, queue: "asyncio.Queue") -> None:
    while True:
        tx = await queue.get()
        sent = False
        try:
            sent = await asyncio.wait_for(post(db, tx), timeout=30)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"withdraw feed failed: {e}")
        finally:
            queue.task_done()
        if sent:
            await asyncio.sleep(GAP)


def post_background(db, tx: Dict[str, Any]) -> None:
    """Queue the post: the approval never waits for Telegram, and posts go out one at a time, GAP seconds apart —
    the auto-payout approves dozens at once."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _feed.get("loop") is not loop:
        queue = asyncio.Queue(maxsize=1000)
        _feed.update(loop=loop, queue=queue, task=loop.create_task(_worker(db, queue)))
    try:
        _feed["queue"].put_nowait({k: tx[k] for k in FIELDS if tx.get(k)})
    except asyncio.QueueFull:
        logger.warning("withdraw feed: queue full, post dropped")


def create_withdraw_feed_admin_router(db, admin_dependency) -> APIRouter:
    router = APIRouter(prefix="/api/admin/withdraw-feed", tags=["withdraw-feed"])

    @router.get("")
    async def r_get(_=Depends(admin_dependency)):
        return {**await get_settings(db), "default_chat": default_chat()}

    @router.put("")
    async def r_put(body: Dict[str, Any] = Body(...), _=Depends(admin_dependency)):
        raw = body.get("chat")
        chat = _clean_chat(raw)
        if raw and not chat:
            raise HTTPException(status_code=400, detail="Чат: @username, ссылка t.me/<username> или id чата (-100…)")
        feed = {"on": bool(body.get("on", True)), "chat": chat, "lang": _lang(body.get("lang"))}
        await db.game_settings.update_one({"type": "telegram_settings"},
                                          {"$set": {"type": "telegram_settings", "withdraw_feed": feed}}, upsert=True)
        return {**feed, "default_chat": default_chat()}

    @router.post("/test")
    async def r_test(_=Depends(admin_dependency)):
        cfg = await get_settings(db)
        chat = cfg["chat"] or default_chat()
        if not chat:
            raise HTTPException(status_code=400, detail="Чат не указан")
        sample = {"user_username": "GramCityPlayer", "net_amount": 12.5,
                  "to_address_display": "UQBvW8Z5huBkMJYdnfAEM5JqTNkuWX3diqYENkWsIL0XggGG"}
        if not await post(db, sample, {**cfg, "on": True}):
            raise HTTPException(status_code=502, detail=f"Telegram не принял сообщение в {chat}: "
                                                        "добавьте бота в чат и дайте право писать")
        return {"ok": True, "chat": chat}

    return router
