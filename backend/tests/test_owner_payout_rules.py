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
        report = notify.await_args.kwargs["payload"]           # the end-of-lease report (lease_report.py)
        assert report["kind"] == "zero_lease_report" and report["phase"] == "final"
        assert any("1 500" in (blk.get("note") or "") for blk in report["blocks"])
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
        report = notify.await_args.kwargs["payload"]
        assert report["phase"] == "final" and not any("note" in blk for blk in report["blocks"])
    rs(go)


def test_spent_earned_bonus_is_gone_and_a_later_gift_is_never_taken(monkeypatch):
    """Earned 1.0 on the free business, spent all of it, then got a 1.0 quest reward: the lease end takes nothing."""
    import zero_lease as lease
    from core import wallet
    from core.balance import debit_user_split
    from core.settlement import credit_proceeds, settle
    monkeypatch.setattr("core.notify.notify_user", AsyncMock())

    async def go(db):
        await db.users.insert_one({"id": "u", "balance_ton": 0.0, "bonus_balance": 0.0})
        await db.businesses.insert_one(_zero("z0", "u"))
        assert await credit_proceeds(db, {"id": "u"}, settle({"from_real": 0.0, "from_bonus": 1.0}, 1.0))
        assert (await debit_user_split(db, {"id": "u"}, 0.6))["ok"]                     # a purchase
        assert (await db.businesses.find_one({"id": "z0"}))["lease_bonus_earned"] == pytest.approx(0.4)
        await wallet.transfer(db, "spend-rest", "bonus", wallet.user("u"), "fees:test", 0.4, "test", "x")
        assert (await db.businesses.find_one({"id": "z0"}))["lease_bonus_earned"] == 0
        await db.users.update_one({"id": "u"}, {"$inc": {"bonus_balance": 1.0}})         # quest reward
        assert await lease._expire_zero_business(db, await db.businesses.find_one({"id": "z0"}))
        assert (await db.users.find_one({"id": "u"}))["bonus_balance"] == pytest.approx(1.0)
        assert not await db.transactions.count_documents({"tx_type": "zero_lease_bonus_clawback"})
    rs(go)


def test_free_business_taken_another_way_takes_the_earned_bonus_once(monkeypatch):
    """Seized for inactivity or bought by another player: the earned bonus leaves too, booked once."""
    import zero_lease as lease

    async def go(db):
        await db.users.insert_one({"id": "u", "balance_ton": 0.0, "bonus_balance": 2.0})
        await db.businesses.insert_one(_zero("z0", "u", lease_bonus_earned=1.5))
        biz = await db.businesses.find_one({"id": "z0"})
        user = await db.users.find_one({"id": "u"})
        assert await lease.take_lease_bonus(db, biz, user) == pytest.approx(1.5)
        assert await lease.take_lease_bonus(db, biz, user) == 0         # the same business is never taken twice
        assert (await db.users.find_one({"id": "u"}))["bonus_balance"] == pytest.approx(0.5)
        assert await db.transactions.count_documents({"tx_type": "zero_lease_bonus_clawback"}) == 1
        await assert_no_negatives(db)
    rs(go)


def _business_sale_world(monkeypatch):
    from server_parts import server
    import core.sale_notify
    from unittest.mock import Mock
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    monkeypatch.setattr(server, "_notify_after_commit", AsyncMock(), raising=False)

    async def setup(db, buyer_real, buyer_bonus):
        monkeypatch.setattr(server, "db", db)
        await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
        await db.users.insert_many([
            {"id": "buyer", "balance_ton": buyer_real, "bonus_balance": buyer_bonus},
            {"id": "seller", "balance_ton": 0.0, "bonus_balance": 0.0}])
        await db.businesses.insert_many([
            {"id": "own", "owner": "buyer", "level": 1, "business_type": "helios"},       # may pay with bonus
            {"id": "sold", "owner": "seller", "level": 2, "business_type": "helios", "listing_id": "LL",
             "plot_id": "p1"}])
        await db.plots.insert_one({"id": "p1", "owner": "seller", "on_sale": True, "listing_id": "LL",
                                   "x": 1, "y": 1, "island_id": "ton_island"})
        await db.land_listings.insert_one({
            "id": "LL", "plot_id": "p1", "status": "active", "price": 1.0, "seller_id": "seller", "x": 1, "y": 1,
            "tax_amount": 0.1, "seller_receives": 0.9, "business_id": "sold",
            "business": {"id": "sold", "name": "Helios", "level": 2},
            "created_at": datetime.now(timezone.utc).isoformat()})
        from types import SimpleNamespace
        return await server.buy_land_from_market(server.BuyLandRequest(listing_id="LL"),
                                                 SimpleNamespace(id="buyer", wallet_address=None))
    return setup


@pytest.mark.parametrize("real,bonus,seller_real,seller_bonus,paid_to", [
    (5.0, 0.0, 0.9, 0.0, "real"),        # paid real → real
    (0.0, 5.0, 0.0, 0.9, "bonus"),       # paid bonus → bonus
    (5.0, 0.4, 0.54, 0.36, "mixed"),     # bonus first (0.4), then real (0.6): 60 / 40 after the 10 % tax
])
def test_business_sale_pays_the_seller_in_the_buyers_asset(monkeypatch, real, bonus, seller_real, seller_bonus,
                                                           paid_to):
    setup = _business_sale_world(monkeypatch)

    async def go(db):
        await setup(db, real, bonus)
        seller = await db.users.find_one({"id": "seller"})
        assert seller["balance_ton"] == pytest.approx(seller_real)
        assert seller["bonus_balance"] == pytest.approx(seller_bonus)
        assert (await db.businesses.find_one({"id": "sold"}))["owner"] == "buyer"
        tx = await db.transactions.find_one({"type": "business_sale"})
        assert tx["seller_paid_to"] == paid_to
        assert tx["seller_real"] == pytest.approx(seller_real) and tx["seller_bonus"] == pytest.approx(seller_bonus)
        await assert_no_negatives(db)
    rs(go)


def test_warehouse_value_basis_follows_the_business_level_not_the_payout_asset(monkeypatch):
    """The City pays everyone bonus, but a level 1+ player's warehouse is still valued at the City buy price."""
    from server_parts import server
    from types import SimpleNamespace

    async def go(db):
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_many([{"id": "p1", "resources": {"energy": 10}}, {"id": "p0", "resources": {"energy": 10}}])
        await db.businesses.insert_many([{"id": "b1", "owner": "p1", "level": 2}, _zero("z0", "p0")])
        assert (await server.get_my_warehouse_value(SimpleNamespace(id="p1")))["basis"] == "city_market"
        assert (await server.get_my_warehouse_value(SimpleNamespace(id="p0")))["basis"] == "level0"
    rs(go)


@pytest.mark.parametrize("seller_level,seller_real,seller_bonus,to_treasury", [
    (None, 0.0, 0.9, 0.9),     # no business: bonus; the buyer's real goes to the City treasury
    (0, 0.0, 0.9, 0.9),        # a free (level-0) business elsewhere: the same
    (1, 0.9, 0.0, 0.0),        # level 1+: paid in the buyer's asset (real)
])
def test_bare_land_sale_follows_the_seller_rule(monkeypatch, seller_level, seller_real, seller_bonus, to_treasury):
    from server_parts import server
    import core.sale_notify
    from types import SimpleNamespace
    from unittest.mock import Mock
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    monkeypatch.setattr(server, "_notify_after_commit", AsyncMock(), raising=False)

    async def go(db):
        monkeypatch.setattr(server, "db", db)
        await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
        await db.users.insert_many([
            {"id": "buyer", "balance_ton": 5.0, "bonus_balance": 0.0},
            {"id": "seller", "balance_ton": 0.0, "bonus_balance": 0.0}])
        if seller_level is not None:
            await db.businesses.insert_one({"id": "other", "owner": "seller", "level": seller_level,
                                            "business_type": "helios", "is_zero_business": seller_level == 0,
                                            "plot_id": "p2"})
        await db.plots.insert_one({"id": "p1", "owner": "seller", "on_sale": True, "listing_id": "LL",
                                   "x": 1, "y": 1, "island_id": "ton_island"})
        await db.land_listings.insert_one({
            "id": "LL", "plot_id": "p1", "status": "active", "price": 1.0, "seller_id": "seller", "x": 1, "y": 1,
            "tax_amount": 0.1, "seller_receives": 0.9, "created_at": datetime.now(timezone.utc).isoformat()})
        await server.buy_land_from_market(server.BuyLandRequest(listing_id="LL"),
                                          SimpleNamespace(id="buyer", wallet_address=None))
        seller = await db.users.find_one({"id": "seller"})
        assert seller["balance_ton"] == pytest.approx(seller_real)
        assert seller["bonus_balance"] == pytest.approx(seller_bonus)
        fund = await db.platform_ledger.find_one({"kind": "bonus_settlement_real"})
        assert (fund["real_ton"] if fund else 0.0) == pytest.approx(to_treasury)
        if to_treasury:
            import ledger
            z = (await ledger.summary(db))["zero_fund"]
            assert z["period_real_ton"] == pytest.approx(to_treasury) and z["all_time_count"] == 1
            assert [d["real_ton"] for d in z["daily"]] == [pytest.approx(to_treasury)]
        await assert_no_negatives(db)
    rs(go)
