"""Approved withdrawals in the game chat (withdraw_feed.py) and the bot's silence in groups (owner, 6 Dec 2026).

- every completed payout (withdrawals.approve) is posted to the chat: the name and the wallet half hidden, no tx link;
- the admin turns it off / sets the chat and the language; a sample post checks the bot can write there;
- the bot never answers anything in a group / supergroup / channel (it answered «/start@MissRose_bot» in the chat).
"""
import asyncio
import os
import sys

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))

import withdraw_feed as wf  # noqa: E402
import withdrawals as wd  # noqa: E402
from tests.test_withdrawals_flow import FakeTon, _world  # noqa: E402

ADDR = "UQBvW8Z5huBkMJYdnfAEM5JqTNkuWX3diqYENkWsIL0XggGG"


def test_masks_hide_half():
    assert wf.mask_name("Sanya") == "San**"
    n = wf.mask_name("@kirill_ton")
    assert n.startswith("kiri") and n.count("*") == len("kirill_ton") // 2 and "@" not in n
    assert wf.mask_name("") == "—" and wf.mask_name("A") == "A"
    m = wf.mask_address(ADDR)
    q = len(ADDR) // 4
    assert m == f"{ADDR[:q]}…{ADDR[-q:]}" and ADDR not in m
    assert sum(c != "…" for c in m) == len(ADDR) // 2           # exactly half the characters are shown
    assert wf.mask_address("short") == "•••"
    t = wf.feed_text({"user_username": "<b>x</b>yz", "net_amount": 1234.5}, "ru", ADDR)
    assert "Вывод одобрен" in t and "1 234.5 GRAM" in t and "&lt;b&gt;" in t and ADDR not in t
    assert "tonviewer" not in t and "Withdrawal approved" in wf.feed_text({"net_amount": 1}, "en", ADDR)


def test_clean_chat_and_default(monkeypatch):
    assert wf._clean_chat("https://t.me/gramcity_chat") == "@gramcity_chat"
    assert wf._clean_chat("@gramcity_chat") == "@gramcity_chat"
    assert wf._clean_chat("-1001234567890") == "-1001234567890"
    assert wf._clean_chat("javascript:alert(1)") == "" and wf._clean_chat("@a b") == ""
    monkeypatch.delenv("TELEGRAM_CHAT_URL", raising=False)
    assert wf.default_chat() == "@gramcity_chat"
    monkeypatch.setenv("TELEGRAM_CHAT_URL", "https://t.me/other_chat")
    assert wf.default_chat() == "@other_chat"


def test_approve_posts_to_the_chat_masked(monkeypatch):
    monkeypatch.delenv("TELEGRAM_CHAT_URL", raising=False)
    monkeypatch.setattr(wf, "GAP", 0)

    async def go():
        db, bot, _ = await _world(monkeypatch, FakeTon())
        posts = []

        async def send_message(chat_id, text, **kw):
            posts.append((str(chat_id), text))
            return True
        bot.send_message = send_message
        import telegram_bot
        monkeypatch.setattr(telegram_bot, "_to_friendly_address_static", lambda a: ADDR if a == "0:abc" else a)
        await wd.approve(db, "t1")
        await wf._feed["queue"].join()                              # the post runs in the background queue
        feed = [p for p in posts if p[0] == "@gramcity_chat"]
        assert len(feed) == 1
        text = feed[0][1]
        assert "An3***" in text and "An3412" not in text          # the name, half hidden
        assert ADDR not in text and wf.mask_address(ADDR) in text
        assert "1.0185 GRAM" in text and "tonviewer" not in text

        # the admin turns it off → nothing more is posted
        await db.game_settings.insert_one({"type": "telegram_settings", "withdraw_feed": {"on": False}})
        assert await wf.post(db, {"user_username": "x", "net_amount": 1}) is False
    asyncio.run(go())


def test_admin_router_saves_and_validates(monkeypatch):
    monkeypatch.delenv("TELEGRAM_CHAT_URL", raising=False)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    db = mongomock_motor.AsyncMongoMockClient()["wf"]
    app = FastAPI()
    app.include_router(wf.create_withdraw_feed_admin_router(db, lambda: {"id": "admin"}))
    sent = []

    class Bot:
        async def send_message(self, chat_id, text, **kw):
            sent.append(chat_id)
            return chat_id != "@nobot_here"
    import telegram_bot
    monkeypatch.setattr(telegram_bot, "get_telegram_bot", lambda: Bot())
    c = TestClient(app)
    r = c.get("/api/admin/withdraw-feed").json()
    assert r["on"] is True and r["lang"] == "ru" and r["chat"] == "" and r["default_chat"] == "@gramcity_chat"
    assert c.put("/api/admin/withdraw-feed", json={"chat": "not a chat"}).status_code == 400
    r = c.put("/api/admin/withdraw-feed", json={"on": True, "chat": "t.me/my_game_chat", "lang": "en"}).json()
    assert r["chat"] == "@my_game_chat" and r["lang"] == "en"
    assert c.post("/api/admin/withdraw-feed/test").json() == {"ok": True, "chat": "@my_game_chat"}
    c.put("/api/admin/withdraw-feed", json={"on": False, "chat": "@nobot_here"})
    assert c.post("/api/admin/withdraw-feed/test").status_code == 502   # the bot cannot write there → said so
    assert sent == ["@my_game_chat", "@nobot_here"]


def test_bot_is_silent_in_groups(monkeypatch):
    import core.ref_links
    import telegram_bot

    async def bot_name(db):
        return "GramCityBot"
    monkeypatch.setattr(core.ref_links, "bot_username", bot_name)

    async def go():
        bot = telegram_bot.TelegramBot.__new__(telegram_bot.TelegramBot)
        bot.db = None
        calls = []

        async def admin_id():
            return "-100777"                                   # the admin set his team's group as the admin chat

        async def handle_command(*a, **kw):
            calls.append("cmd")
            return {"ok": True}

        async def handle_callback_query(cq):
            calls.append("cb")
            return {"ok": True}
        bot.get_admin_telegram_id = admin_id
        bot.handle_command = handle_command
        bot.handle_callback_query = handle_callback_query

        def msg(chat_id, kind, text):
            return {"message": {"chat": {"id": chat_id, "type": kind}, "from": {"id": 1}, "text": text}}

        def cb(chat_id, kind):
            return {"callback_query": {"id": "1", "data": "x", "from": {"id": 1},
                                       "message": {"chat": {"id": chat_id, "type": kind}}}}
        for kind in ("group", "supergroup", "channel"):            # the game chat: nothing at all
            await bot.process_webhook(msg(-100, kind, "/start@MissRose_bot"))
            await bot.process_webhook(msg(-100, kind, "/start"))
            await bot.process_webhook(cb(-100, kind))
        assert calls == []
        # the admin's own group: the withdrawal card buttons work, another bot's command is still ignored
        await bot.process_webhook(cb(-100777, "supergroup"))
        assert calls == ["cb"]
        await bot.process_webhook(msg(-100777, "supergroup", "/start@MissRose_bot"))
        assert calls == ["cb"]
        assert await bot._answers_in({"id": -100777, "type": "supergroup"}, "/stats@gramcitybot")
        assert await bot._answers_in({"id": 5, "type": "private"}, "/start@MissRose_bot")
    asyncio.run(go())
