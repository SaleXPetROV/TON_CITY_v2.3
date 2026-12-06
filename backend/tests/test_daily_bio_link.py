"""The daily reward needs the player's referral link in his Telegram bio («О себе»), checked by the bot (getChat).

    cd backend && python -m pytest tests/test_daily_bio_link.py -q
"""
import asyncio

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
import routes.tasks as T  # noqa: E402

UID = "8f14e45f-ceea-467f-a0e6-1d6a2c9b7e01"


def test_the_link_is_found_in_any_form():
    assert T.bio_has_ref_link(f"Строю город 🏙 t.me/GramCityBot?start={UID}", UID)
    assert T.bio_has_ref_link(f"https://t.me/GramCityBot/play?startapp={UID.upper()}", UID)
    assert T.bio_has_ref_link(f"gramcity.games/?ref={UID}", UID)
    assert not T.bio_has_ref_link("t.me/GramCityBot?start=someone-else", UID)
    assert not T.bio_has_ref_link(UID, UID)                       # the id alone is not a link
    assert not T.bio_has_ref_link("", UID) and not T.bio_has_ref_link(None, UID)
    # with the game's own places: a link to some other channel next to the id does not count
    game = ["t.me/GramCityBot"]
    assert T.bio_has_ref_link(f"t.me/gramcitybot?start={UID}", UID, game)
    assert not T.bio_has_ref_link(f"t.me/somechannel {UID}", UID, game)


class Bot:
    def __init__(self):
        self.answer = {"ok": True, "bio": ""}
        self.calls = 0

    async def get_user_bio(self, tg):
        self.calls += 1
        return self.answer


def test_the_daily_claim_waits_for_the_link_in_the_bio(monkeypatch):
    async def go():
        import httpx
        import ads
        import quests
        import telegram_bot
        from fastapi import FastAPI
        db = mongomock_motor.AsyncMongoMockClient()["d"]
        await db.users.insert_one({"id": UID, "telegram_id": "777", "language": "ru"})
        await db.users.insert_one({"id": "web", "language": "ru"})                  # no Telegram linked
        await db.game_settings.insert_one({"type": "telegram_settings", "app_url": "https://t.me/GramCityBot"})
        bot = Bot()
        monkeypatch.setattr(telegram_bot, "get_telegram_bot", lambda: bot)
        monkeypatch.setattr(T, "BIO_MIN_GAP", 0.0)      # «Проверить» asks Telegram at most once in 10 s (tested below)

        async def gate_open(*a, **k):
            return True

        async def ads_ok(*a, **k):
            return {"ok": True, "required": 0, "watched": 0}
        monkeypatch.setattr(quests, "has_daily_done", gate_open)
        monkeypatch.setattr(ads, "daily_gate", ads_ok)

        async def no_credit(*a, **k):
            return None
        monkeypatch.setattr(T, "credit_task_reward_bonus", no_credit)
        who = {"id": UID}

        class U:
            @property
            def id(self):
                return who["id"]
        user_router, admin_router, *_ = T.create_tasks_router(db, lambda: U(), lambda: U())
        app = FastAPI()
        app.include_router(user_router)
        app.include_router(admin_router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            d = (await c.get("/api/tasks/daily")).json()
            assert d["bio"]["required"] and not d["bio"]["ok"] and d["bio"]["reason"] == "missing"
            assert d["bio"]["text"] == f"t.me/GramCityBot?start={UID}"            # no https:// — a bio holds 70 chars
            r = await c.post("/api/tasks/daily/claim")
            assert r.status_code == 400 and r.json()["detail"] == "bio_link_required"
            bot.answer = {"ok": True, "bio": f"Мой город: {d['bio']['text']}"}
            assert (await c.get("/api/tasks/daily")).json()["bio"]["ok"] is False      # cached for a minute …
            assert (await c.get("/api/tasks/daily?recheck=1")).json()["bio"]["ok"] is True   # … «Проверить» asks again
            r = await c.post("/api/tasks/daily/claim")
            assert r.status_code == 200 and r.json()["status"] == "claimed"
            monkeypatch.setattr(T, "BIO_MIN_GAP", 10.0)
            n = bot.calls
            for _ in range(5):                                    # spamming «Проверить» does not reach Telegram
                await c.get("/api/tasks/daily?recheck=1")
            assert bot.calls == n
            monkeypatch.setattr(T, "BIO_MIN_GAP", 0.0)
            bot.answer = {"ok": False, "error": "not_started"}
            who["id"] = "web"
            assert (await c.get("/api/tasks/daily")).json()["bio"]["reason"] == "no_telegram"
            # Telegram does not answer: the reward is not held back
            who["id"] = UID
            await db.users.update_one({"id": UID}, {"$set": {"daily_last_claim": "2000-01-01"}})
            bot.answer = {"ok": False, "error": "unavailable"}
            assert (await c.get("/api/tasks/daily?recheck=1")).json()["bio"]["ok"] is True
            # … but a flood limit (429) is not an outage: the check is not skipped
            bot.answer = {"ok": False, "error": "busy"}
            b = (await c.get("/api/tasks/daily?recheck=1")).json()["bio"]
            assert b["ok"] is False and b["reason"] == "busy"
            assert (await c.post("/api/tasks/daily/claim")).json()["detail"] == "bio_link_required"
            # the admin switches the rule off
            r = await c.put("/api/admin/tasks/daily-rewards", json={"rewards": [10, 20], "require_bio_link": False})
            assert r.json()["require_bio_link"] is False
            bot.answer = {"ok": True, "bio": ""}
            assert (await c.get("/api/tasks/daily")).json()["bio"] == {"required": False, "ok": True, "reason": "", "text": ""}
            r = await c.put("/api/admin/tasks/daily-rewards", json={"rewards": [10, 20]})   # the old admin page: kept
            assert r.json()["require_bio_link"] is False
    asyncio.run(go())
