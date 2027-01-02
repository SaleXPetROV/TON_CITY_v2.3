"""Regression tests for the second security pass (Nov 2026, items 1–12 + the bot withdrawal).

    cd backend && python -m pytest tests/test_security_fixes_2.py -q

1/2  payouts: to the request's own address; wallet changed → review; no refund once TON may have left; refund by id
3    the bot no longer creates withdrawal requests
4    rate-limit / IP key cannot be faked with client headers
5    2FA codes are limited per account (Telegram login)
6    notification variables are escaped; nicknames carry no markup
7    reset codes never reach the logs
8    parallel business upgrades cannot overspend
9    the injection guard checks every JSON media type FastAPI parses
10   avatars: only real pictures, re-encoded
11   password-reset requests: per-address cooldown
12   unmounted duplicate route modules are gone
"""
import asyncio
import base64
import importlib
import io
import logging
from types import SimpleNamespace

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
from fastapi import HTTPException  # noqa: E402


def run(c):
    return asyncio.run(c)


def _db(name="sec2"):
    return mongomock_motor.AsyncMongoMockClient()[name]


# ── 1/2: payouts ───────────────────────────────────────────────────────────────
A = "0:" + "11" * 32
B = "0:" + "22" * 32


class _FakeTon:
    def __init__(self, exc=None):
        self.calls, self.exc = [], exc

    async def send_ton_payout(self, dest_address, amount_ton, mnemonics, user_username=""):
        self.calls.append(dest_address)
        if self.exc:
            raise self.exc
        return "hash-1"


async def _setup(db, current_wallet=A, **tx_extra):
    await db.users.insert_one({"id": "u1", "username": "p", "raw_address": current_wallet, "wallet_address": current_wallet,
                               "balance_ton": 0.0})
    await db.users.insert_one({"id": "bank", "balance_ton": 0.0})
    tx = {"id": "w1", "user_id": "u1", "status": "pending", "user_wallet": A, "to_address": A, "user_raw_address": A,
          "amount_ton": 2.0, "net_amount": 1.9, "commission": 0.1, **tx_extra}
    await db.transactions.insert_one(tx)


@pytest.fixture
def wd(monkeypatch):
    import withdrawals
    import ton_integration
    import core.notify as cn
    monkeypatch.setattr(cn, "notify_user_background", lambda *a, **k: None)

    async def _no_card(db, tx):
        return None
    monkeypatch.setattr(withdrawals, "update_admin_card", _no_card)

    def use(fake):
        monkeypatch.setattr(ton_integration, "ton_client", fake)
        return withdrawals
    return use


def test_payout_goes_to_the_request_address_and_pays_the_bank(wd):
    fake = _FakeTon()
    w = wd(fake)

    async def go():
        db = _db()
        await _setup(db, bank_fee=0.05, bank_owner="bank")
        r = await w.approve(db, "w1", seed="seed words", auto=True)
        assert r["status"] == "completed" and fake.calls == [A]
        tx = await db.transactions.find_one({"id": "w1"})
        assert tx["status"] == "completed" and tx["auto_processed"] is True
        assert (await db.users.find_one({"id": "bank"}))["balance_ton"] == pytest.approx(0.05)
    run(go())


def test_wallet_changed_after_the_request_stops_the_payout(wd):
    fake = _FakeTon()
    w = wd(fake)

    async def go():
        db = _db()
        await _setup(db, current_wallet=B)
        with pytest.raises(w.WithdrawalError) as e:
            await w.approve(db, "w1", seed="s")
        assert e.value.status_code == 409 and fake.calls == []
        assert (await db.transactions.find_one({"id": "w1"}))["status"] == "needs_review"
        assert (await db.users.find_one({"id": "u1"}))["balance_ton"] == 0.0          # no refund, no payout
    run(go())


def test_old_request_without_address_uses_a_wallet_only_if_linked_before_it():
    import withdrawals as w
    tx = {"created_at": "2026-11-20T10:00:00+00:00"}
    assert w.payout_destination(tx, {"raw_address": A, "wallet_linked_at": "2026-11-01T00:00:00+00:00"}) == (A, None)
    assert w.payout_destination(tx, {"raw_address": B, "wallet_linked_at": "2026-11-21T00:00:00+00:00"}) == (None, "wallet_changed")
    assert w.payout_destination(tx, {}) == (None, "no_destination")
    assert w.payout_destination({"wallet_address": A}, {"raw_address": A}) == (A, None)     # old bot requests


def test_refused_payout_refunds_by_account_id_only(wd):
    w = wd(_FakeTon(exc=RuntimeError("network refused")))

    async def go():
        db = _db()
        await _setup(db)
        # someone else now has the request's wallet: the refund must NOT go to him
        await db.users.insert_one({"id": "other", "wallet_address": A, "raw_address": A, "balance_ton": 0.0})
        await db.users.update_one({"id": "u1"}, {"$set": {"raw_address": A}})
        with pytest.raises(Exception):
            await w.approve(db, "w1", seed="s")
        assert (await db.users.find_one({"id": "u1"}))["balance_ton"] == pytest.approx(2.0)
        assert (await db.users.find_one({"id": "other"}))["balance_ton"] == 0.0
        assert (await db.transactions.find_one({"id": "w1"}))["status"] == "failed"
    run(go())


def test_unknown_outcome_is_never_refunded(wd):
    from ton_integration import PayoutAmbiguous
    w = wd(_FakeTon(exc=PayoutAmbiguous("h", "timeout")))

    async def go():
        db = _db()
        await _setup(db)
        with pytest.raises(w.WithdrawalError):
            await w.approve(db, "w1", seed="s")
        assert (await db.transactions.find_one({"id": "w1"}))["status"] == "needs_review"
        assert (await db.users.find_one({"id": "u1"}))["balance_ton"] == 0.0
    run(go())


def test_background_payout_uses_the_same_rules(wd):
    fake = _FakeTon()
    wd(fake)
    import background_tasks as bt

    async def go():
        db = _db()
        await _setup(db, current_wallet=B)
        await bt.process_single_withdrawal(db, {"id": "w1"}, "seed")
        assert fake.calls == [] and (await db.transactions.find_one({"id": "w1"}))["status"] == "needs_review"
    run(go())


# ── 3: the bot ─────────────────────────────────────────────────────────────────
def test_bot_withdraw_creates_nothing():
    from telegram_bot import TelegramBot
    sent = []

    async def find_user_by_telegram(chat_id, username):
        return {"id": "u1", "language": "ru", "balance_ton": 50.0, "wallet_address": A}

    async def play_url(page=""):
        return "https://t.me/CityBot/play"

    async def safe_send_menu(chat_id, text, reply_markup=None, **k):
        sent.append((text, reply_markup))
        return True
    fake = SimpleNamespace(find_user_by_telegram=find_user_by_telegram, _play_url=play_url,
                           safe_send_menu=safe_send_menu)            # no `db`: touching it would fail the test
    assert run(TelegramBot.cmd_withdraw(fake, "1", "p", "1", ["5"])) == {"ok": True}
    assert "приложении" in sent[0][0] and sent[0][1]["inline_keyboard"][0][0]["url"] == "https://t.me/CityBot/play"


# ── 4: client IP ───────────────────────────────────────────────────────────────
def test_rate_limit_key_ignores_client_headers():
    from security_middleware import _get_identifier

    def req(headers, peer="10.0.0.2"):
        scope = {"type": "http", "headers": [(k.encode(), v.encode()) for k, v in headers.items()], "client": (peer, 1)}
        return SimpleNamespace(scope=scope, client=SimpleNamespace(host=peer), headers=headers)
    real = {"x-real-ip": "77.88.55.60", "x-forwarded-for": "1.2.3.4, 77.88.55.60"}
    assert _get_identifier(req(real)) == "77.88.55.60"
    assert _get_identifier(req({**real, "cf-connecting-ip": "9.9.9.9"})) == "77.88.55.60"   # not from Cloudflare
    # straight from the internet (no proxy): forwarding headers are ignored altogether
    assert _get_identifier(req({"x-forwarded-for": "8.8.8.8", "x-real-ip": "8.8.4.4"}, peer="95.31.18.119")) == "95.31.18.119"


# ── 5: 2FA attempts (Telegram login) ───────────────────────────────────────────
def test_telegram_2fa_is_locked_after_five_wrong_codes(monkeypatch):
    import pyotp
    from server_parts import server as srv
    from routes import telegram_auth as ta
    from security.totp_crypto import encrypt_secret
    db = _db()
    monkeypatch.setattr(srv, "db", db)
    secret = pyotp.random_base32()
    run(db.users.insert_one({"id": "u2", "username": "tg", "is_2fa_enabled": True, "two_factor_secret": encrypt_secret(secret)}))
    pre = ta._make_preauth_token("u2")
    for _ in range(5):
        with pytest.raises(HTTPException) as e:
            run(ta.telegram_verify_2fa({"pre_auth_token": pre, "totp_code": "000000"}))
        assert e.value.status_code == 401
    with pytest.raises(HTTPException) as e:                                   # even the right code is refused now
        run(ta.telegram_verify_2fa({"pre_auth_token": pre, "totp_code": pyotp.TOTP(secret).now()}))
    assert e.value.status_code == 429


# ── 6: notifications ───────────────────────────────────────────────────────────
def test_notification_variables_are_escaped_and_nicknames_are_plain():
    from core.notif_i18n import render
    from auth_handler import validate_username
    _, msg = render("contract_break_mutual", "ru", resource="Холод", amount=1, price=2, partner="<img src=x>", cid="1")
    assert "<img" not in msg and "&lt;img src=x&gt;" in msg
    _, msg = render("withdrawal_approved", "ru", amount="1.0", tx_line="<code>abc</code>")   # server-built HTML stays
    for bad in ("<b>x</b>", "a\"b", "x'y", "a&b"):
        with pytest.raises(HTTPException):
            validate_username(bad)
    assert validate_username("Саня_01 a.b-c") == "Саня_01 a.b-c"


# ── 7: logs ────────────────────────────────────────────────────────────────────
def test_reset_code_is_not_logged(caplog, monkeypatch):
    import core.shared_dict as sd
    import email_service
    db = _db()
    monkeypatch.setattr(sd, "_db", lambda: db)
    caplog.set_level(logging.DEBUG)
    run(email_service.store_reset_code("someone@x.io", "Zz9SECRET"))
    assert "Zz9SECRET" not in caplog.text
    row = run(db[sd.COLLECTION].find_one({}))                             # nor is it readable in the database
    assert "Zz9SECRET" not in str(row) and "someone@x.io" not in str(row)
    assert run(email_service.verify_reset_code("someone@x.io", "Zz9SECRET"))[0] is True


# ── 8: parallel upgrades ───────────────────────────────────────────────────────
def test_parallel_upgrades_cannot_overspend(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from core.dependencies import get_current_user
    from core.models import User
    from routes.business_mgmt import create_business_mgmt_router
    from game_systems import BusinessEconomics
    db = _db()
    app = FastAPI()
    app.include_router(create_business_mgmt_router(db))
    app.dependency_overrides[get_current_user] = lambda: User(id="u3", username="p3", email="p3@x.io")
    import routes.business_mgmt as bm
    orig = bm._helper_gui
    state = {}

    async def both_read_first(*a, **k):      # the race: BOTH requests read the balance before either one pays
        r = await orig(*a, **k)
        await state["barrier"].wait()
        return r
    monkeypatch.setattr(bm, "_helper_gui", both_read_first)

    async def go():
        state["barrier"] = asyncio.Barrier(2)
        biz = {"business_type": "helios", "level": 1, "owner": "u3", "durability": 100}
        ok, cost = BusinessEconomics.can_upgrade(biz)
        price = cost.get("city", cost.get("ton", 0)) / 1000.0
        res = {cost["resource_type"]: 10 ** 6} if cost.get("resource_type") else {}
        await db.users.insert_one({"id": "u3", "email": "p3@x.io", "username": "p3", "balance_ton": price * 1.5,
                                   "bonus_balance": 0.0, "resources": res})
        await db.businesses.insert_many([{**biz, "id": "b1"}, {**biz, "id": "b2"}])
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            r = await asyncio.gather(c.post("/api/business/b1/upgrade"), c.post("/api/business/b2/upgrade"))
        codes = sorted(x.status_code for x in r)
        u = await db.users.find_one({"id": "u3"})
        assert codes[0] == 200 and codes[1] in (400, 409), [x.text for x in r]
        assert u["balance_ton"] >= -1e-9
        levels = sorted([(await db.businesses.find_one({"id": i}))["level"] for i in ("b1", "b2")])
        assert levels == [1, 2]
    run(go())


# ── 9: injection guard ─────────────────────────────────────────────────────────
def test_injection_guard_checks_every_json_media_type():
    from fastapi import Body, FastAPI
    from fastapi.testclient import TestClient
    from core.injection_guard import InjectionGuard, _is_json
    assert _is_json("application/json") and _is_json("application/vnd.api+json; charset=utf-8")
    assert not _is_json("text/plain") and not _is_json("multipart/form-data")
    app = FastAPI()

    @app.post("/x")
    async def x(body: dict = Body(...)):
        return body
    app.add_middleware(InjectionGuard)
    c = TestClient(app)
    for ct in ("application/json", "application/vnd.x+json"):
        r = c.post("/x", content=b'{"email": {"$ne": null}}', headers={"content-type": ct})
        assert r.status_code == 400, ct


# ── 10: avatar ─────────────────────────────────────────────────────────────────
def test_avatar_only_real_pictures_reencoded():
    from PIL import Image
    from auth_handler import normalize_avatar
    buf = io.BytesIO()
    Image.new("RGB", (900, 600), (200, 30, 30)).save(buf, "PNG")
    out = normalize_avatar("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())
    assert out.startswith("data:image/webp;base64,")
    im = Image.open(io.BytesIO(base64.b64decode(out.split(",", 1)[1])))
    assert max(im.size) == 256
    for bad in ("https://evil.example/pixel.gif", "hello", "data:image/svg+xml;base64,PHN2Zy8+",
                "data:image/png;base64," + base64.b64encode(b"not an image").decode()):
        with pytest.raises(HTTPException):
            normalize_avatar(bad)


# ── 11: reset cooldown ─────────────────────────────────────────────────────────
def test_password_reset_requests_have_a_cooldown(monkeypatch):
    import auth_handler as ah
    import core.shared_dict as sd
    db = _db()
    monkeypatch.setattr(sd, "_db", lambda: db)
    assert run(ah._reset_request_allowed("x@y.io")) is True
    assert run(ah._reset_request_allowed("X@y.io")) is False               # same address, within a minute
    for allowed in (True, True, True, True, False):                        # 5 in an hour
        run(ah._reset_gap.pop("x@y.io"))                                   # a minute has passed
        assert run(ah._reset_request_allowed("x@y.io")) is allowed


# ── 12: dead route modules ─────────────────────────────────────────────────────
def test_unmounted_route_copies_are_gone():
    for mod in ("routes.withdrawal", "security.withdrawal_handler"):
        with pytest.raises(ImportError):
            importlib.import_module(mod)
    import security.passkey_handler as ph
    import security.totp_handler as th
    assert not hasattr(ph, "create_passkey_routes") and not hasattr(th, "create_totp_routes")
