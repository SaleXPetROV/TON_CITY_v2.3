"""Links to the game in the bot's messages. Owner, 23 Dec 2026: every message a player gets from the bot opens the game
as a Telegram Mini App, never the website in a browser. The only exception is the support agents' panel.

    miniapp_url(db, "wallet")   → https://t.me/<bot>/<app>?startapp=go-wallet   — a button of one of our messages
    player_message(db, chat, text, markup)  — the last check before sending: a link to our own site in a text or a button
                                  (an announcement written in the admin, an old template) becomes the Mini App link

A Telegram start parameter allows only letters, digits, _ and -, so a page travels as a short name; the web app turns it
back into a path (frontend/src/lib/startPages.js — the same table, tests/test_miniapp_links.py compares the two).
"""
from __future__ import annotations

import html
import logging
import os
import re
import time
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

logger = logging.getLogger(__name__)

DEFAULT_APP = "https://t.me/gramcity_games_bot/gramcity"
SITE = "gramcity.games"

# short name → page of the web app
PAGES: Dict[str, str] = {
    "businesses": "/my-businesses",
    "upgrade": "/my-businesses?upgrade=1",      # the upgrade window of the leased (level-0) business
    "map": "/ton-island",
    "sale": "/ton-island?sale=1",
    "trading": "/trading",
    "purchases": "/trading?tab=operations&sub=purchases",
    "supplies": "/trading?tab=operations&sub=supplies",
    "wallet": "/settings?tab=wallet",
    "settings": "/settings",
    "security": "/security",
    "support": "/support-only",
    "wiki": "/wiki",
    "tasks": "/tasks",
    "games": "/games",
    "season": "/season",
    "city-pass": "/city-pass",
    "credit": "/credit",
    "marketplace": "/marketplace",
    "resources": "/resources",
    "analytics": "/analytics",
    "leaderboard": "/leaderboard",
    "community": "/community",
    "alliance": "/alliance",
    "chat": "/chat",
    "history": "/history",
    "blackout": "/blackout",
    "roadmap": "/roadmap",
    "calculator": "/calculator",
    "more": "/more",
    "terms": "/terms",
    "privacy": "/privacy",
}
_BY_PATH = {v: k for k, v in PAGES.items()}
_WIKI = re.compile(r"^/wiki/([A-Za-z0-9_-]{1,60})$")

_hosts: Dict[str, Any] = {"at": 0.0, "v": set()}
_main: Dict[str, Any] = {"at": -1e9, "v": True}
HOSTS_TTL = 300.0


async def _main_app(db) -> bool:
    """Does the bot have a Main Mini App (BotFather → Bot Settings → Configure Mini App)? getMe says so. Without it
    Telegram drops `startapp` of a bare t.me/<bot> link and only the chat opens. Not known (no answer) — yes."""
    if time.monotonic() - _main["at"] < HOSTS_TTL:
        return _main["v"]
    ok = True
    try:
        import aiohttp
        from telegram_bot import TELEGRAM_API_BASE, _telegram_proxy, get_telegram_bot
        bot = get_telegram_bot()
        token = await bot.get_bot_token() if bot else ""
        if token:
            r = await (await bot._get_session()).get(f"{TELEGRAM_API_BASE}/bot{token}/getMe", proxy=_telegram_proxy(),
                                                     timeout=aiohttp.ClientTimeout(total=5))
            me = (await r.json()).get("result") or {}
            ok = me.get("has_main_web_app") is not False
    except Exception as e:  # noqa: BLE001
        logger.debug(f"getMe has_main_web_app: {e}")
    if not ok:
        logger.warning("The bot has no Mini App: set «Ссылка на Mini App» in the admin or enable it in BotFather — "
                       "until then the bot's buttons open the website")
    _main.update(at=time.monotonic(), v=ok)
    return ok


async def app_base(db) -> str:
    """t.me address of the Mini App; '' — the bot has none (no link in the admin and none in BotFather)."""
    from core.ref_links import miniapp_base
    try:
        base = await miniapp_base(db)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"app_base: {e}")
        base = ""
    if not base:
        return DEFAULT_APP                      # no bot is configured at all
    named = len([p for p in urlparse(base).path.split("/") if p]) >= 2
    return base if named or await _main_app(db) else ""


async def miniapp_url(db, page: str = "", start: str = "") -> str:
    """The Mini App, opened on `page` (a name from PAGES or "wiki-<slug>"); `start` — a raw start parameter (an
    inviter's id or go-<page>). A bot without any Mini App: the same page of the website, so the button still works."""
    if start.startswith("go-"):
        page, start = start[3:], ""
    base = await app_base(db)
    if not base:
        site = await _site(db)
        if start:
            return f"{site}/?ref={start}"
        return site + (f"/wiki/{page[5:]}" if page.startswith("wiki-") else PAGES.get(page, ""))
    param = start or (f"go-{page}" if page else "")
    sep = "&" if "?" in base else "?"
    if param:
        return f"{base}{sep}startapp={param}"
    named = len([p for p in urlparse(base).path.split("/") if p]) >= 2
    return base if named else f"{base}{sep}startapp"        # t.me/<bot> alone would open the chat, not the app


async def _site(db) -> str:
    try:
        gs = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0, "app_url": 1}) or {}
    except Exception:  # noqa: BLE001
        gs = {}
    for u in (gs.get("app_url"), os.environ.get("PUBLIC_APP_URL")):
        p = urlparse(str(u or "").strip())
        if p.scheme == "https" and p.hostname and p.hostname not in ("t.me", "telegram.me"):
            return f"https://{p.netloc}"
    return f"https://{SITE}"


def is_page_start(param: Any) -> bool:
    """A start parameter that opens a page, not an inviter's id ("my_businesses": lease buttons sent before 23 Dec 2026)."""
    p = str(param or "")
    return p.startswith("go-") or p == "my_businesses"


def start_for(url: str) -> Optional[Tuple[str, str]]:
    """(page, start) of a link to our site; None — not a page for players (the agent panel, the admin, a file, the API)."""
    u = urlparse(url)
    q = parse_qs(u.query)
    path = u.path.rstrip("/") or "/"
    if path == "/":
        ref = (q.get("ref") or q.get("startapp") or [""])[0]
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ref):
            return "", ref
        return ("support" if q.get("support") == ["open"] else ""), ""
    keep = "&".join(f"{k}={q[k][0]}" for k in ("tab", "sub", "sale", "upgrade") if q.get(k))
    name = _BY_PATH.get(f"{path}?{keep}") or _BY_PATH.get(path)
    if name:
        return name, ""
    m = _WIKI.match(path)
    return (f"wiki-{m.group(1)}", "") if m else None


async def _site_hosts(db) -> Set[str]:
    """The domains the game itself is served from."""
    if _hosts["v"] and time.monotonic() - _hosts["at"] < HOSTS_TTL:
        return _hosts["v"]
    urls = [f"https://{SITE}"] + [os.environ.get(k) or "" for k in (
        "PUBLIC_APP_URL", "FRONTEND_URL", "PUBLIC_URL", "BACKEND_URL", "REACT_APP_BACKEND_URL", "WEBAUTHN_ORIGIN")]
    try:
        gs = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0, "app_url": 1}) or {}
        sp = await db.support_settings.find_one({"_id": "main"}, {"public_url": 1}) or {}
        urls += [str(gs.get("app_url") or ""), str(sp.get("public_url") or "")]
    except Exception as e:  # noqa: BLE001
        logger.debug(f"site hosts: {e}")
    hosts = set()
    for u in urls:
        h = (urlparse(u if "://" in u else f"https://{u}").hostname or "").lower() if u else ""
        if h and h not in ("t.me", "telegram.me", "localhost", "127.0.0.1"):
            hosts |= {h, h[4:] if h.startswith("www.") else f"www.{h}"}
    _hosts.update(at=time.monotonic(), v=hosts)
    return hosts


def invalidate() -> None:
    _hosts.update(at=0.0, v=set())
    _main.update(at=-1e9, v=True)


async def _to_miniapp(db, url: str) -> str:
    target = start_for(url)
    if target is None or not await app_base(db):
        return url
    return await miniapp_url(db, target[0], target[1])


async def player_message(db, chat_id: Any, text: Optional[str], markup: Optional[Dict[str, Any]]):
    """(text, markup) with every link to a page of our site turned into the Mini App link. Private chats only: a post
    of the channel or a group is not a bot message to a player. Never raises — an unchanged message is still sent."""
    if db is None or not str(chat_id).isdigit():
        return text, markup
    try:
        hosts = await _site_hosts(db)
        if text and any(h in text.lower() for h in hosts):
            # with or without https:// — Telegram makes a link of a bare domain too; not an e-mail, not a subdomain
            alt = "|".join(re.escape(h) for h in sorted(hosts, key=len, reverse=True))
            rx = re.compile(rf"(?<![\w@./-])(?:https?://)?(?:{alt})(?![\w.:-]*\w)(?:[/?#][^\s\"'<>]*)?", re.I)
            out, pos = [], 0
            for m in rx.finditer(text):
                raw = m.group(0).rstrip(".,;:!?)»")
                url = html.unescape(raw if "://" in raw else f"https://{raw}")
                new = await _to_miniapp(db, url)
                if new != url:
                    out += [text[pos:m.start()], html.escape(new)]
                    pos = m.start() + len(raw)
            text = "".join(out) + text[pos:]
        if markup and markup.get("inline_keyboard"):
            rows = []
            for row in markup["inline_keyboard"]:
                new_row = []
                for b in row:
                    if isinstance(b, dict):
                        url = b.get("url") or (b.get("web_app") or {}).get("url") or ""
                        if (urlparse(url).hostname or "").lower() in hosts:
                            new = await _to_miniapp(db, url)
                            if new != url:
                                b = {**{k: v for k, v in b.items() if k != "web_app"}, "url": new}
                    new_row.append(b)
                rows.append(new_row)
            markup = {**markup, "inline_keyboard": rows}
    except Exception as e:  # noqa: BLE001
        logger.warning(f"player_message: {e}")
    return text, markup
