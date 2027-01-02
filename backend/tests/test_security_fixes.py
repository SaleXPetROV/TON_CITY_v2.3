"""Regression tests for the security fixes (Nov 2026 review, items 1–9).

    cd backend && python -m pytest tests/test_security_fixes.py -q

1  /api/auth/wallet-check is gone (it logged in as any wallet without a signature)
2  ton_proof is always required; a stateInit must hash to the proven address; no untrusted-key fallback
3  /api/auth/link-wallet needs ton_proof; a new wallet starts a withdrawal hold
4  a nickname cannot contain "@"; a token subject matching two accounts opens neither
5  adding a passkey needs the password / 2FA code (rate-limited); it starts a withdrawal hold
6  the personal socket /api/ws/{key} needs the owner's token
7  /api/telegram/link-callback is gone
8  API docs are off unless ENABLE_API_DOCS=1
9  only a LOGIN token opens an account (not the 2FA pre-auth / biometry / support tokens)
"""
import asyncio
import base64
import hashlib
import time
from datetime import datetime, timedelta, timezone

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")

import jwt  # noqa: E402
from fastapi import HTTPException  # noqa: E402


def run(c):
    return asyncio.run(c)


def _fresh_db(name="secfix"):
    return mongomock_motor.AsyncMongoMockClient()[name]


def _all_paths():
    from server_parts import server
    from fastapi.routing import APIRoute, APIWebSocketRoute

    def walk(routes, prefix=""):
        for r in routes:
            if type(r).__name__ == "_IncludedRouter":
                yield from walk(r.original_router.routes, prefix + r.include_context.prefix)
            elif isinstance(r, (APIRoute, APIWebSocketRoute)):
                yield r.path if (prefix and r.path.startswith(prefix)) else prefix + r.path
            elif getattr(r, "path", None):
                yield r.path
    return set(walk(server.app.routes))


# ── items 1, 7, 8: removed endpoints, docs off ─────────────────────────────────
def test_dangerous_endpoints_are_gone_and_docs_are_off():
    paths = _all_paths()
    assert "/api/auth/wallet-check" not in paths
    assert "/api/telegram/link-callback" not in paths
    assert "/api/auth/verify-wallet" in paths and "/api/auth/link-wallet" in paths   # sanity: the walk works
    from server_parts import server
    assert server.app.openapi_url is None and server.app.docs_url is None and server.app.redoc_url is None
    assert "/openapi.json" not in paths and "/docs" not in paths


# ── item 9: token kinds; item 4: ambiguous subject ─────────────────────────────
def test_only_login_tokens_are_access_tokens():
    from core.auth_tokens import decode_access_token
    key = "k" * 32
    ok = jwt.encode({"sub": "a@x.io", "exp": int(time.time()) + 60}, key, algorithm="HS256")
    assert decode_access_token(ok, key)["sub"] == "a@x.io"
    for extra in ({"preauth": True}, {"typ": "withdraw"}, {"typ": "setup"}, {"aud": "support_agent", "agent_tg_id": "1"}):
        bad = jwt.encode({"sub": "u-1", "exp": int(time.time()) + 60, **extra}, key, algorithm="HS256")
        with pytest.raises(jwt.InvalidTokenError):
            decode_access_token(bad, key)


def test_ambiguous_subject_opens_no_account():
    from core.auth_tokens import find_user_by_sub

    async def go():
        db = _fresh_db()
        await db.users.insert_many([{"id": "victim", "email": "boss@city.io"},
                                    {"id": "attacker", "username": "boss@city.io"},
                                    {"id": "solo", "email": "solo@city.io"}])
        assert await find_user_by_sub(db, "boss@city.io") is None          # two accounts → nobody
        assert (await find_user_by_sub(db, "solo@city.io"))["id"] == "solo"
        assert (await find_user_by_sub(db, "solo"))["id"] == "solo"         # new-style sub = id
        assert await find_user_by_sub(db, "") is None
    run(go())


def test_main_dependency_refuses_preauth_and_ambiguous_tokens(monkeypatch):
    from server_parts import server as srv
    from fastapi.security import HTTPAuthorizationCredentials
    db = _fresh_db()
    monkeypatch.setattr(srv, "db", db)

    def creds(payload):
        tok = jwt.encode({**payload, "exp": int(time.time()) + 60}, srv.SECRET_KEY, algorithm=srv.ALGORITHM)
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=tok)

    async def go():
        await db.users.insert_many([{"id": "victim", "email": "boss@city.io", "username": "Boss"},
                                    {"id": "attacker", "username": "boss@city.io"}])
        with pytest.raises(HTTPException) as e:                                # 2FA not passed yet
            await srv.get_current_user(creds({"sub": "victim", "preauth": True}))
        assert e.value.status_code == 401
        with pytest.raises(HTTPException) as e:                                # nickname == victim's e-mail
            await srv.get_current_user(creds({"sub": "boss@city.io"}))
        assert e.value.status_code in (401, 404)
        assert (await srv.get_current_user(creds({"sub": "Boss"}))).id == "victim"
    run(go())


def test_nickname_cannot_look_like_an_email():
    from auth_handler import validate_username
    with pytest.raises(HTTPException):
        validate_username("boss@city.io")
    assert validate_username("  Boss_01 ") == "Boss_01"


# ── item 2: ton_proof binds the stateInit to the address ───────────────────────
def _wallet(seed: bytes):
    """A wallet-v4-like stateInit carrying an ed25519 key; returns (signing key, state_init b64, address)."""
    from nacl.signing import SigningKey
    from pytoniq_core import Address, StateInit, begin_cell
    sk = SigningKey(hashlib.sha256(seed).digest())
    data = begin_cell().store_uint(0, 32).store_uint(698983191, 32).store_bytes(bytes(sk.verify_key)).store_bit(0).end_cell()
    code = begin_cell().store_uint(0xC0DE, 16).end_cell()
    cell = StateInit(code=code, data=data).serialize()
    addr = Address((0, cell.hash)).to_str(is_user_friendly=True, is_bounceable=False)
    return sk, base64.b64encode(cell.to_boc()).decode(), addr


def _proof(sk, state_init_b64, address, payload="nonce-1", domain="localhost"):
    from core import ton_proof as tp
    ts = int(time.time())
    inner = tp._build_inner_message(address, domain, ts, payload)
    sign_hash = hashlib.sha256(b"\xff\xff" + tp.TON_CONNECT_PREFIX + hashlib.sha256(inner).digest()).digest()
    return {"timestamp": ts, "domain": {"lengthBytes": len(domain), "value": domain},
            "signature": base64.b64encode(sk.sign(sign_hash).signature).decode(),
            "payload": payload, "state_init": state_init_b64}


def test_ton_proof_accepts_the_owner_and_rejects_a_foreign_state_init(monkeypatch):
    from core import ton_proof as tp
    monkeypatch.delenv("TON_PROOF_ALLOWED_DOMAINS", raising=False)
    sk, si, addr = _wallet(b"owner")
    pk = bytes(sk.verify_key).hex()                       # TonConnect sends wallet.account.publicKey as a hint
    tp.verify_ton_proof(address=addr, proof=_proof(sk, si, addr), now_ts=int(time.time()), expected_payload="nonce-1",
                        trusted_pubkey_hint=pk)
    # attacker: HIS stateInit + key, signing for the VICTIM's address
    _, _, victim = _wallet(b"victim")
    with pytest.raises(tp.TonProofError, match="does not belong"):
        tp.verify_ton_proof(address=victim, proof=_proof(sk, si, victim), now_ts=int(time.time()), expected_payload="nonce-1",
                            trusted_pubkey_hint=pk)
    # no stateInit and no on-chain key: the client's publicKey hint alone is never trusted
    p = _proof(sk, si, addr)
    p.pop("state_init")
    with pytest.raises(tp.TonProofError):
        tp.verify_ton_proof(address=addr, proof=p, now_ts=int(time.time()), expected_payload="nonce-1",
                            trusted_pubkey_hint=bytes(sk.verify_key).hex())
    assert tp.is_ton_proof_required() is True


def test_verify_wallet_without_proof_is_refused(monkeypatch):
    from fastapi.testclient import TestClient
    from server_parts import server as srv
    monkeypatch.setattr(srv, "db", _fresh_db())
    _, _, addr = _wallet(b"someone")
    r = TestClient(srv.app).post("/api/auth/verify-wallet", json={"address": addr})
    assert r.status_code == 401 and "ton_proof" in r.text


# ── item 3: link-wallet needs a proof; a new wallet starts a hold ──────────────
def test_link_wallet_needs_a_proof_and_starts_a_hold(monkeypatch):
    from server_parts import server as srv
    import auth_handler as ah
    from core.security_hold import active_hold
    db = _fresh_db()
    monkeypatch.setattr(srv, "db", db)
    monkeypatch.delenv("TON_PROOF_ALLOWED_DOMAINS", raising=False)
    sent = []

    async def fake_notify(db_, user, key, hours=24):
        sent.append(key)
    import core.security_hold as sh
    monkeypatch.setattr(sh, "notify_change", fake_notify)

    async def go():
        await db.users.insert_one({"id": "u1", "email": "u1@x.io"})
        me = await db.users.find_one({"id": "u1"})
        sk, si, addr = _wallet(b"u1-wallet")
        with pytest.raises(HTTPException) as e:                                   # address alone
            await ah.link_wallet(ah.LinkWalletRequest(wallet_address=addr), me)
        assert e.value.status_code == 401
        _, _, other = _wallet(b"not-mine")                                         # someone else's address
        await db.wallet_proof_payloads.insert_one({"payload": "n1", "expires_at": time.time() + 600})
        with pytest.raises(HTTPException):
            await ah.link_wallet(ah.LinkWalletRequest(wallet_address=other, proof=_proof(sk, si, other, "n1"),
                                                            public_key=bytes(sk.verify_key).hex()), me)
        await db.wallet_proof_payloads.insert_one({"payload": "n2", "expires_at": time.time() + 600})
        r = await ah.link_wallet(ah.LinkWalletRequest(wallet_address=addr, proof=_proof(sk, si, addr, "n2"),
                                                                public_key=bytes(sk.verify_key).hex()), me)
        assert r["status"] == "success"
        u = await db.users.find_one({"id": "u1"})
        assert u["wallet_address"] and active_hold(u) and sent == ["security_wallet_changed"]
        assert await db.wallet_proof_payloads.count_documents({"payload": "n2"}) == 0       # nonce is single-use
    run(go())


def test_hold_never_shortens_and_expires():
    from core.security_hold import active_hold, start_hold

    async def go():
        db = _fresh_db()
        await db.users.insert_one({"id": "u", "security_hold_until": (datetime.now(timezone.utc) + timedelta(hours=40)).isoformat()})
        until = await start_hold(db, {"id": "u"}, "wallet_changed")
        assert until > datetime.now(timezone.utc) + timedelta(hours=39)
        assert active_hold({"security_hold_until": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}) is None
    run(go())


# ── item 5: re-authentication for a passkey ────────────────────────────────────
def test_reauth_password_or_code_with_attempt_limit():
    from auth_handler import pwd_context
    from core.reauth import require_reauth, MAX_FAILS

    async def go():
        db = _fresh_db()
        await db.users.insert_one({"id": "p", "hashed_password": pwd_context.hash("s3cret-pass")})
        await db.users.insert_one({"id": "w"})                                   # wallet-only: nothing to confirm with
        await require_reauth(db, await db.users.find_one({"id": "w"}), None)
        with pytest.raises(HTTPException) as e:
            await require_reauth(db, await db.users.find_one({"id": "p"}), None)
        assert e.value.detail == "reauth_required"
        await require_reauth(db, await db.users.find_one({"id": "p"}), "s3cret-pass")
        for _ in range(MAX_FAILS):
            with pytest.raises(HTTPException) as e:
                await require_reauth(db, await db.users.find_one({"id": "p"}), "wrong")
            assert e.value.detail == "reauth_invalid"
        with pytest.raises(HTTPException) as e:                                 # locked even with the right one
            await require_reauth(db, await db.users.find_one({"id": "p"}), "s3cret-pass")
        assert e.value.status_code == 429
    run(go())


# ── item 6: the personal socket ────────────────────────────────────────────────
def test_personal_socket_needs_the_owners_token(monkeypatch):
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from server_parts import server as srv
    db = _fresh_db()
    monkeypatch.setattr(srv, "db", db)
    run(db.users.insert_many([{"id": "victim", "email": "v@x.io"}, {"id": "me", "email": "me@x.io"}]))
    mine = jwt.encode({"sub": "me@x.io", "iat": time.time(), "exp": int(time.time()) + 60}, srv.SECRET_KEY, algorithm=srv.ALGORITHM)
    c = TestClient(srv.app)

    def closed_with_4003(key, frame):
        with c.websocket_connect(f"/api/ws/{key}") as ws:
            ws.send_json(frame)
            with pytest.raises(WebSocketDisconnect) as e:
                ws.receive_json()
            return e.value.code == 4003

    assert closed_with_4003("victim", {"type": "ping"})                          # no token
    assert closed_with_4003("victim", {"action": "auth", "token": mine})         # someone else's key
    with c.websocket_connect("/api/ws/me") as ws:                                  # own key → works
        ws.send_json({"action": "auth", "token": mine})
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
