"""Owner's payout rules (decided 20 Dec 2026):

• a seller with no business or a level-0 one is paid on the bonus balance, whatever the buyer paid with;
• a level 1+ seller is paid in the buyer's asset (a mixed payment — in the same proportion after tax);
• the bonus earned while holding a free (level-0) business is taken back with it when the lease ends
  (only that bonus, at most what the bonus balance still holds).

Real transactions on a throw-away database of the local replica set (GRAM_TEST_MONGO).
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "tz"))
from tzkit import assert_no_negatives, rs  # noqa: E402

PAST = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()


def _zero(bid="z0", owner="u", **extra):
    return {"id": bid, "owner": owner, "business_type": "helios", "level": 0, "is_zero_business": True,
            "expires_at": PAST, "plot_id": "p-" + bid, **extra}


def test_seller_rule_depends_on_the_sellers_business_only():
    import zero_business as zb

    async def go(db):
        await db.businesses.insert_many([_zero("z0", "zero"), {"id": "b1", "owner": "paid", "level": 1}])
        assert await zb.seller_paid_in_bonus(db, {"nobody"}) is True        # no business → bonus
        assert await zb.seller_paid_in_bonus(db, {"zero"}) is True          # level 0 → bonus
        assert await zb.seller_paid_in_bonus(db, {"paid"}) is False         # level 1+ → the buyer's asset
    rs(go)


def test_mixed_payment_reaches_a_level1_seller_in_the_same_proportion():
    from core.settlement import settle
    split = settle({"from_real": 0.3, "from_bonus": 0.7}, 0.9)             # 10 % tax
    assert split.real == pytest.approx(0.27) and split.bonus == pytest.approx(0.63)
    assert split.paid_to == "mixed" and split.converted_real == 0
    only_bonus = settle({"from_real": 0.3, "from_bonus": 0.7}, 0.9, bonus_only=True)
    assert only_bonus.real == 0 and only_bonus.bonus == pytest.approx(0.9)
    assert only_bonus.converted_real == pytest.approx(0.27)                # booked to the City treasury


def test_bonus_credit_is_counted_only_on_a_free_business():
    from core.settlement import credit_proceeds, settle

    async def go(db):
        await db.users.insert_many([{"id": "u", "balance_ton": 0.0, "bonus_balance": 0.0},
                                    {"id": "v", "balance_ton": 0.0, "bonus_balance": 0.0}])
        await db.businesses.insert_many([_zero("z0", "u"), {"id": "b1", "owner": "v", "level": 1}])
        bonus = settle({"from_real": 0.0, "from_bonus": 1.0}, 0.9)
        assert await credit_proceeds(db, {"id": "u"}, bonus)
        assert await credit_proceeds(db, {"id": "v"}, bonus)
        assert await credit_proceeds(db, {"id": "u"}, settle({"from_real": 1.0, "from_bonus": 0.0}, 0.9))
        assert (await db.businesses.find_one({"id": "z0"}))["lease_bonus_earned"] == pytest.approx(0.9)
        assert "lease_bonus_earned" not in await db.businesses.find_one({"id": "b1"})
    rs(go)


def test_lease_end_takes_back_only_the_bonus_earned_on_the_free_business(monkeypatch):
    import zero_lease as lease
    notify = AsyncMock()
    monkeypatch.setattr("core.notify.notify_user", notify)

    async def go(db):
        # 3.0 bonus from gifts/quests stays; 1.5 earned on the free business goes
        await db.users.insert_one({"id": "u", "balance_ton": 2.0, "bonus_balance": 4.5, "businesses_owned": ["z0"]})
        await db.businesses.insert_one(_zero("z0", "u", lease_bonus_earned=1.5))
        await db.plots.insert_one({"id": "p-z0", "owner": "u", "business_id": "z0"})
        biz = await db.businesses.find_one({"id": "z0"})
        assert await lease._expire_zero_business(db, biz) is True
        assert await lease._expire_zero_business(db, biz) is False       # the next sweep changes nothing
        u = await db.users.find_one({"id": "u"})
        assert u["bonus_balance"] == pytest.approx(3.0) and u["balance_ton"] == 2.0
        assert not await db.businesses.count_documents({})
        entries = await db.platform_ledger.find({"kind": "zero_lease_bonus_clawback"}).to_list(5)
        assert len(entries) == 1 and entries[0]["ton"] == pytest.approx(1.5) and entries[0]["real_ton"] == 0
        tx = await db.transactions.find_one({"tx_type": "zero_lease_bonus_clawback"})
        assert tx["amount_ton"] == pytest.approx(-1.5) and tx["user_id"] == "u"
        assert notify.await_args.kwargs["i18n_key"] == "zero_lease_expired_bonus"
        assert notify.await_args.kwargs["i18n_vars"]["city"] == "1 500"
    rs(go)


def test_lease_end_never_takes_more_than_the_bonus_balance_holds(monkeypatch):
    import zero_lease as lease
    monkeypatch.setattr("core.notify.notify_user", AsyncMock())

    async def go(db):
        await db.users.insert_one({"id": "u", "balance_ton": 1.0, "bonus_balance": 0.4})   # the rest was spent
        await db.businesses.insert_one(_zero("z0", "u", lease_bonus_earned=2.0))
        assert await lease._expire_zero_business(db, await db.businesses.find_one({"id": "z0"}))
        u = await db.users.find_one({"id": "u"})
        assert u["bonus_balance"] == 0 and u["balance_ton"] == 1.0
        await assert_no_negatives(db)
    rs(go)


def test_lease_end_without_earned_bonus_keeps_the_bonus_balance(monkeypatch):
    import zero_lease as lease
    notify = AsyncMock()
    monkeypatch.setattr("core.notify.notify_user", notify)

    async def go(db):
        await db.users.insert_one({"id": "u", "balance_ton": 0.0, "bonus_balance": 3.0})
        await db.businesses.insert_one(_zero("z0", "u"))
        assert await lease._expire_zero_business(db, await db.businesses.find_one({"id": "z0"}))
        assert (await db.users.find_one({"id": "u"}))["bonus_balance"] == 3.0
        assert not await db.transactions.count_documents({"tx_type": "zero_lease_bonus_clawback"})
        assert notify.await_args.kwargs["i18n_key"] == "zero_lease_expired"
    rs(go)
