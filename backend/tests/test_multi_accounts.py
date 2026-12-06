"""Мульти-аккаунты: every signal in one group with a risk, the admin's decision, held automatic payouts."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))

import multi_accounts as ma  # noqa: E402

NOW = datetime.now(timezone.utc)


async def _world():
    ma.invalidate()
    db = mongomock_motor.AsyncMongoMockClient()["multi"]
    for uid, name, ref in [("a", "alpha", None), ("b", "beta", "a"), ("c", "gamma", None), ("d", "delta", None),
                           ("e", "eps", None), ("f", "phi", None), ("g", "family1", None), ("h", "family2", None)]:
        await db.users.insert_one({"id": uid, "username": name, "referrerId": ref, "balance_ton": 1.0,
                                   "created_at": (NOW - timedelta(days=ord(uid))).isoformat()})
    seen = {"first_seen": NOW, "last_seen": NOW, "hits": 3}
    # a + b: one app storage and one IP → high; b invited by a (a friend bonus farmed)
    await db.user_devices.insert_many([{"dev": "D1", "kind": "id", "user_id": u, **seen} for u in ("a", "b")])
    await db.user_ips.insert_many([{"ip_bidx": "I1", "ip_enc": "1.1.1.1", "user_id": u, **seen} for u in ("a", "b")])
    # c + d: withdrew to the same wallet → linked (medium: nothing else)
    await db.transactions.insert_many([
        {"id": f"w{u}", "tx_type": "withdrawal", "user_id": u, "user_wallet": "0:" + "ab" * 32, "status": "completed",
         "net_amount": 2.0, "created_at": (NOW - timedelta(days=3)).isoformat()} for u in ("c", "d")])
    # e + f: only one shared IP → not linked
    await db.user_ips.insert_many([{"ip_bidx": "I2", "ip_enc": "2.2.2.2", "user_id": u, **seen} for u in ("e", "f")])
    # g + h: a fingerprint + an IP → linked, medium
    await db.user_devices.insert_many([{"dev": "F1", "kind": "fp", "user_id": u, **seen} for u in ("g", "h")])
    await db.user_ips.insert_many([{"ip_bidx": "I3", "ip_enc": "3.3.3.3", "user_id": u, **seen} for u in ("g", "h")])
    return db


def test_groups_from_every_signal_with_a_risk():
    async def go():
        db = await _world()
        data = await ma.build(db)
        by = {frozenset(a["id"] for a in g["accounts"]): g for g in data["groups"]}
        assert set(by) == {frozenset("ab"), frozenset("cd"), frozenset("gh")}      # e + f: one IP links nobody
        ab = by[frozenset("ab")]
        assert ab["level"] == "high" and ab["score"] == 5 and ab["signals"] == ["device", "ip"]
        assert ab["self_referrals"] == 1 and next(a for a in ab["accounts"] if a["id"] == "b")["invited_by"] == "a"
        assert {e["signal"] for e in ab["evidence"]} == {"device", "ip"}
        cd = by[frozenset("cd")]
        assert cd["level"] == "medium" and cd["signals"] == ["wallet"] and cd["withdrawn_ton"] == 4.0
        assert by[frozenset("gh")]["level"] == "medium"
        assert data["groups"][0] is ab                                           # the high risk first
        assert ma.group_key(["b", "a"]) == ab["key"]
    asyncio.run(go())


def test_a_huge_shared_ip_links_nobody_but_a_huge_shared_device_is_a_farm():
    async def go():
        ma.invalidate()
        db = mongomock_motor.AsyncMongoMockClient()["multi_big"]
        users = [f"u{i}" for i in range(ma.BIG_GROUP + 1)]
        await db.users.insert_many([{"id": u, "username": u} for u in users])
        await db.user_devices.insert_many([{"dev": "POPULAR", "kind": "fp", "user_id": u, "first_seen": NOW,
                                            "last_seen": NOW} for u in users])
        await db.user_ips.insert_many([{"ip_bidx": "MOBILE", "ip_enc": "5.5.5.5", "user_id": u, "first_seen": NOW,
                                        "last_seen": NOW} for u in users])
        assert (await ma.build(db))["groups"] == []                 # an operator's IP + a popular phone model
        await db.user_devices.insert_many([{"dev": "ONE-INSTALL", "kind": "id", "user_id": u, "first_seen": NOW,
                                            "last_seen": NOW} for u in users])
        ma.invalidate()
        (g,) = (await ma.build(db))["groups"]
        assert g["count"] == len(users) and g["level"] == "high"   # one random install id on 26 accounts
    asyncio.run(go())


def test_crowding_the_shared_ip_with_throwaway_accounts_does_not_release_a_held_payout():
    async def go():
        db = await _world()                                         # a + b: one device + one IP → high
        assert await ma.hold_for(db, "b") is not None
        junk = [f"j{i}" for i in range(ma.BIG_GROUP)]
        await db.users.insert_many([{"id": u, "username": u} for u in junk])
        seen = {"first_seen": NOW, "last_seen": NOW}
        await db.user_ips.insert_many([{"ip_bidx": "I1", "ip_enc": "1.1.1.1", "user_id": u, **seen} for u in junk])
        await db.user_devices.insert_many([{"dev": "D1", "kind": "id", "user_id": u, **seen} for u in junk[:3]])
        ma.invalidate()
        data = await ma.build(db)
        g = next(g for g in data["groups"] if "b" in {a["id"] for a in g["accounts"]})
        assert g["level"] == "high" and {"a", "b"} <= {a["id"] for a in g["accounts"]}
        assert await ma.hold_for(db, "b") is not None
    asyncio.run(go())


def test_auto_payout_waits_for_the_admin_until_not_multi(monkeypatch):
    async def go():
        from fastapi import FastAPI
        import httpx
        import withdrawals as wd
        db = await _world()
        await db.transactions.insert_one({"id": "t1", "tx_type": "withdrawal", "status": "pending", "user_id": "b",
                                          "net_amount": 1.0, "created_at": NOW.isoformat()})
        with pytest.raises(wd.WithdrawalError) as e:
            await wd.approve(db, "t1", auto=True)
        assert e.value.status_code == 409
        tx = await db.transactions.find_one({"id": "t1"})
        assert tx["status"] == "pending" and tx["auto_hold"]["accounts"] == 2       # still pending, nothing paid
        assert "Автовыплата на паузе" in wd.admin_card_text(tx)
        # a member of a medium group is paid automatically (only high risk waits)
        assert await ma.hold_for(db, "c") is None

        app = FastAPI()
        app.include_router(ma.create_multi_accounts_router(db, lambda: type("A", (), {"email": "boss@x"})()))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            d = (await c.get("/api/admin/multi")).json()
            assert d["totals"]["high"] == 1 and d["totals"]["held"] == 1 and d["held"][0]["id"] == "t1"
            assert d["totals"]["self_referrals"] == 1
            assert [len(g["accounts"]) for g in (await c.get("/api/admin/multi?level=high")).json()["groups"]] == [2]
            assert (await c.get("/api/admin/multi?q=delta")).json()["groups"][0]["signals"] == ["wallet"]
            key = ma.group_key(["a", "b"])
            # a stale group (an account joined since) is refused
            r = await c.post("/api/admin/multi/review", json={"key": key, "user_ids": ["a", "b", "c"], "decision": "not_multi"})
            assert r.status_code == 400
            r = await c.post("/api/admin/multi/review", json={"key": key, "user_ids": ["a", "b"], "decision": "not_multi",
                                                              "note": "брат и сестра"})
            assert r.json() == {"ok": True, "lifted": 1}
            assert "auto_hold" not in await db.transactions.find_one({"id": "t1"})
            assert await ma.hold_for(db, "b") is None
            d = (await c.get("/api/admin/multi")).json()
            assert all(g["key"] != key for g in d["groups"])                       # hidden …
            g = next(g for g in (await c.get("/api/admin/multi?show_reviewed=true")).json()["groups"] if g["key"] == key)
            assert g["review"] == "not_multi" and g["review_note"] == "брат и сестра"   # … unless asked
            # the hold switched off
            await c.post("/api/admin/multi/review", json={"key": key, "user_ids": ["a", "b"], "decision": "clear"})
            assert (await ma.hold_for(db, "b")) is not None
            assert (await c.put("/api/admin/multi/settings", json={"hold_auto_payouts": False})).json() == {"hold_auto_payouts": False}
            assert await ma.hold_for(db, "b") is None
            csv = (await c.get("/api/admin/multi/export.csv")).content.decode("utf-8-sig")
            assert "alpha" in csv and "высокий" in csv
    asyncio.run(go())


def test_two_fingerprints_and_an_ip_stay_medium_and_a_review_covers_part_of_the_group():
    async def go():
        ma.invalidate()
        db = mongomock_motor.AsyncMongoMockClient()["multi_fp"]
        await db.users.insert_many([{"id": u, "username": u} for u in ("x", "y")])
        seen = {"first_seen": NOW, "last_seen": NOW}
        await db.user_devices.insert_many([{"dev": "FP", "kind": "fp", "user_id": u, **seen} for u in ("x", "y")])
        await db.user_ips.insert_many([{"ip_bidx": "IPX", "ip_enc": "9.9.9.9", "user_id": u, **seen} for u in ("x", "y")])
        await db.fingerprints.insert_many([{"visitor_id": "V", "user_id": u, "created_at": NOW} for u in ("x", "y")])
        g = (await ma.build(db))["groups"][0]
        assert g["score"] == 5 and g["level"] == "medium"          # same phone model + home Wi-Fi: no hold
        assert await ma.hold_for(db, "x") is None
        # a «не мульти» decision on a bigger set (another period) covers this group too
        await db.multi_account_reviews.insert_one({"key": "other", "user_ids": ["x", "y", "z"], "decision": "not_multi"})
        ma.invalidate()
        assert (await ma.build(db))["groups"][0]["review"] == "not_multi"
    asyncio.run(go())


def test_old_wallet_links_are_outside_the_period():
    async def go():
        ma.invalidate()
        db = mongomock_motor.AsyncMongoMockClient()["multi_old"]
        await db.users.insert_many([{"id": u, "username": u} for u in ("p", "q")])
        await db.transactions.insert_many([
            {"id": f"o{u}", "tx_type": "withdrawal", "user_id": u, "user_wallet": "0:" + "cd" * 32, "status": "completed",
             "net_amount": 1.0, "created_at": (NOW - timedelta(days=200)).isoformat()} for u in ("p", "q")])
        assert (await ma.build(db, 30))["groups"] == []
        assert len((await ma.build(db, 90))["groups"]) == 0         # still older than 90 days
    asyncio.run(go())
