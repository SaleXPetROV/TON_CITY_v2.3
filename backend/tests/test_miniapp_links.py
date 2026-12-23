"""Owner, 23 Dec 2026: every message a player gets from the bot opens the Mini App, not the website; the support agents'
panel is the only exception."""
import asyncio
import json
import os
import re
import sys

import pytest

_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
sys.path.insert(0, _BACKEND)
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "test_db")
mongomock_motor = pytest.importorskip("mongomock_motor")

from core import miniapp_links as ml, ref_links  # noqa: E402

APP = "https://t.me/CityBot/play"
CHAT = "123456"


def run(coro):
    return asyncio.run(coro)


async def _db(link=APP, app_url="https://city.example"):
    ml.invalidate()
    ref_links.invalidate()
    db = mongomock_motor.AsyncMongoMockClient()["links"]
    await db.game_settings.insert_one({"type": "telegram_settings", "miniapp_link": link, "app_url": app_url})
    await db.admin_settings.insert_one({"type": "telegram_bot", "bot_username": "CityBot"})
    return db


@pytest.fixture(autouse=True)
def _clean():
    yield
    ml.invalidate()
    ref_links.invalidate()


def test_the_frontend_knows_every_page():
    src = open(os.path.join(_BACKEND, "..", "frontend", "src", "lib", "startPages.js"), encoding="utf-8").read()
    body = src[src.index("START_PAGES = {"):src.index("};")]
    front = dict(re.findall(r"^  '?([\w-]+)'?: '([^']+)',$", body, re.M))
    assert front == ml.PAGES
    app = open(os.path.join(_BACKEND, "..", "frontend", "src", "App.js"), encoding="utf-8").read()
    for path in ml.PAGES.values():
        assert f'path="{path.split("?")[0]}"' in app, path


def test_every_wiki_article_has_a_start_parameter():
    from wiki_content import ARTICLES
    for a in ARTICLES:
        assert ml.start_for(f"https://x.io/wiki/{a['slug']}") == (f"wiki-{a['slug']}", ""), a["slug"]


def test_miniapp_url():
    async def go():
        db = await _db()
        assert await ml.miniapp_url(db) == APP
        assert await ml.miniapp_url(db, "wallet") == f"{APP}?startapp=go-wallet"
        assert await ml.miniapp_url(db, start="u-1") == f"{APP}?startapp=u-1"
        db = await _db(link="")                              # only the site is set → the bot's Main Mini App
        assert await ml.miniapp_url(db) == "https://t.me/CityBot?startapp"
        assert await ml.miniapp_url(db, "support") == "https://t.me/CityBot?startapp=go-support"
    run(go())


def test_a_bot_without_any_mini_app_keeps_working_links(monkeypatch):
    async def go():
        import telegram_bot as tb

        class Me(_Resp):
            async def json(self, **_):
                return {"ok": True, "result": {"username": "CityBot", "has_main_web_app": has}}
        db = await _db(link="")
        bot, s = await _bot(db)

        async def get(url, **_):
            return Me()
        s.get = get
        monkeypatch.setattr(tb, "get_telegram_bot", lambda: bot)
        has = False
        assert await ml.miniapp_url(db, "wallet") == "https://city.example/settings?tab=wallet"
        assert await ml.miniapp_url(db, "wiki-first-days") == "https://city.example/wiki/first-days"
        assert (await ml.player_message(db, CHAT, "https://city.example/tasks", None))[0] == "https://city.example/tasks"
        has = True
        ml.invalidate()
        assert await ml.miniapp_url(db, "wallet") == "https://t.me/CityBot?startapp=go-wallet"
    run(go())


def test_site_links_become_the_mini_app():
    async def go():
        db = await _db()
        text = ('<a href="https://gramcity.games">GRAM CITY</a> · https://city.example/trading?tab=operations&amp;sub=supplies. '
                'www.gramcity.games/wiki/first-days, https://gramcity.games/?ref=u-7')
        kb = {"inline_keyboard": [
            [{"text": "a", "url": "https://gramcity.games/tasks"}, {"text": "b", "web_app": {"url": "https://city.example/"}}],
            [{"text": "c", "callback_data": "x"}, {"text": "d", "url": "https://tonviewer.com/transaction/1"}]]}
        t, k = await ml.player_message(db, CHAT, text, kb)
        assert t == (f'<a href="{APP}">GRAM CITY</a> · {APP}?startapp=go-supplies. '
                     f'{APP}?startapp=go-wiki-first-days, {APP}?startapp=u-7')
        assert k["inline_keyboard"] == [
            [{"text": "a", "url": f"{APP}?startapp=go-tasks"}, {"text": "b", "url": APP}],
            [{"text": "c", "callback_data": "x"}, {"text": "d", "url": "https://tonviewer.com/transaction/1"}]]
        assert kb["inline_keyboard"][0][0]["url"] == "https://gramcity.games/tasks"      # the caller's keyboard is untouched
    run(go())


def test_what_stays_as_it_is():
    async def go():
        db = await _db()
        for url in ("https://gramcity.games/panel-x?login_token=T", "https://gramcity.games/api/media/a.png",
                    "https://gramcity.games/promo/rally-banner.png", "https://docs.gramcity.games/x",
                    "https://gramcity.games.evil.io/", "support@gramcity.games"):
            t, k = await ml.player_message(db, CHAT, url, {"inline_keyboard": [[{"text": "x", "url": url}]]})
            assert t == url and k["inline_keyboard"][0][0]["url"] == url, url
        # a channel post is not a bot message to a player
        assert (await ml.player_message(db, "-100123", "https://gramcity.games", None))[0] == "https://gramcity.games"
        assert await ml.player_message(None, CHAT, "https://gramcity.games", None) == ("https://gramcity.games", None)
    run(go())


class _Resp:
    status = 200

    async def json(self, **_):
        return {"ok": True, "result": {}}

    async def text(self):
        return ""


class _Session:
    def __init__(self):
        self.sent = []

    async def post(self, url, json=None, **_):  # noqa: A002
        self.sent.append(json)
        return _Resp()


async def _bot(db):
    import telegram_bot as tb
    bot = tb.TelegramBot.__new__(tb.TelegramBot)
    bot.db, session = db, _Session()

    async def token():
        return "T"

    async def sess():
        return session

    async def subscribed(_):
        return True
    bot.get_bot_token, bot._get_session, bot.is_subscribed, bot.last_failure = token, sess, subscribed, {}
    return bot, session


def test_no_menu_of_the_bot_leads_to_the_website():
    async def go():
        from bot_i18n import bt
        for linked in (False, True):
            db = await _db()
            if linked:
                await db.users.insert_one({"id": "u1", "username": "p", "email": "p@x.io", "telegram_chat_id": CHAT,
                                           "telegram_id": CHAT, "balance_ton": 1.0, "language": "ru"})
            await db.telegram_mappings.insert_one({"chat_id": CHAT, "language": "ru", "username": "p"})
            bot, s = await _bot(db)
            await bot.cmd_start(CHAT, "p", "Имя", [])
            await bot.cmd_status(CHAT, "p", CHAT)
            await bot.cmd_businesses(CHAT, "p", CHAT)
            await bot.cmd_help(CHAT, False)
            await bot.show_support_menu(CHAT)
            await bot.cmd_withdraw(CHAT, "p", CHAT, [])
            await bot.cmd_deposit(CHAT, "p", CHAT)
            await bot.show_link_instructions(CHAT)
            assert len(s.sent) >= 8
            opened = 0
            for m in s.sent:
                raw = json.dumps(m, ensure_ascii=False)
                assert "gramcity.games" not in raw and "city.example" not in raw and "auth=" not in raw, raw
                assert "сайт" not in m["text"].lower(), m["text"]
                for b in [b for r in (m.get("reply_markup") or {}).get("inline_keyboard", []) for b in r if b.get("url")]:
                    assert b["url"].startswith("https://t.me/"), b
                    opened += b["url"].startswith(APP)
            assert opened >= 7
        for lang in ("en", "ru", "es", "zh", "fr", "de", "ja", "ko", "id"):
            for key in ("welcome_new", "how_to_link"):
                assert not re.search(r"website|сайт|sitio|网站|\bsite\b|サイト|웹사이트|situs", bt(key, lang, name="X"), re.I), (key, lang)
    run(go())


def test_the_agent_keeps_the_site_link():
    async def go():
        db = await _db()
        from support_handler import agent_panel_markup
        kb = agent_panel_markup("https://city.example/sys-ops-panel-x9k2m7q?login_token=abc")
        bot, s = await _bot(db)
        await bot.send_message(CHAT, "Панель", reply_markup=kb)
        assert s.sent[0]["reply_markup"] == kb
    run(go())


def test_page_starts_are_not_referral_codes():
    assert ml.is_page_start("go-wallet") and ml.is_page_start("my_businesses")
    assert not ml.is_page_start("7b0c") and not ml.is_page_start(None)
