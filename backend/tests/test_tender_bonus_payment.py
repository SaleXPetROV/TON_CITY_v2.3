"""Owner's rule 11: a tender delivery is paid bonus first, then free real; the deposit never pays it.
When the buyer is short, the contract carries the numbers (funds_gap), shown to the buyer only."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from core import tender_escrow as te
from test_tender_rework import seed
from test_wallet_commands import isolated, balanced

# seed(): price 10 × 10 units = 100 $CITY a day (0.1 GRAM), tax 10 %, buyer deposit 200 $CITY (0.2 GRAM)


async def _set(db, uid, **fields):
    await db.users.update_one({"id": uid}, {"$set": fields})


async def _user(db, uid):
    return await db.users.find_one({"id": uid})


def _deliver(monkeypatch, db, c):
    import deliveries
    monkeypatch.setattr(deliveries, "dispatch", AsyncMock(return_value=None))
    return te.clear_delivery(db, c, datetime.now(timezone.utc))


def test_bonus_pays_when_real_is_only_the_deposit(monkeypatch):
    async def run(db):
        c = await seed(db)
        await _set(db, "b", balance_ton=0.2, bonus_balance=0.1)          # real = exactly the deposit
        result, ok = await _deliver(monkeypatch, db, c)
        assert ok and result["seller_paid_to"] == "bonus"
        b, s = await _user(db, "b"), await _user(db, "s")
        assert b["balance_ton"] == 0.2 and b["bonus_balance"] == 0        # deposit untouched
        assert b["frozen_city_for_tenders"] == 200
        assert s["balance_ton"] == 10.0 and s["bonus_balance"] == pytest.approx(0.09)
        out = await db.transactions.find_one({"type": "contract_payment_out"})
        assert out["from_bonus"] == 0.1 and out["from_real"] == 0
        await balanced(db)
    isolated(run)


def test_mixed_payment_pays_seller_in_proportion(monkeypatch):
    async def run(db):
        c = await seed(db)
        await _set(db, "b", balance_ton=0.26, bonus_balance=0.04)
        result, ok = await _deliver(monkeypatch, db, c)
        assert ok and result["seller_paid_to"] == "mixed"
        b, s = await _user(db, "b"), await _user(db, "s")
        assert b["bonus_balance"] == 0 and b["balance_ton"] == pytest.approx(0.2)
        assert s["balance_ton"] == pytest.approx(10.054) and s["bonus_balance"] == pytest.approx(0.036)
        await balanced(db)
    isolated(run)


def test_seller_without_business_gets_bonus_and_real_goes_to_city(monkeypatch):
    async def run(db):
        c = await seed(db)
        await db.businesses.delete_many({})
        await _set(db, "b", balance_ton=0.3, bonus_balance=0)
        result, ok = await _deliver(monkeypatch, db, c)
        assert ok and result["seller_paid_to"] == "bonus"
        s = await _user(db, "s")
        assert s["balance_ton"] == 10.0 and s["bonus_balance"] == pytest.approx(0.09)
        assert await db.ledger.count_documents({"type": "bonus_settlement_real"}) or \
            await db.platform_ledger.count_documents({"kind": "bonus_settlement_real"})
        await balanced(db)
    isolated(run)


def test_short_buyer_sees_why_and_seller_does_not(monkeypatch):
    from routes import tenders

    async def run(db):
        c = await seed(db)
        await _set(db, "b", balance_ton=0.23, bonus_balance=0.02)        # 30 free + 20 bonus < 100
        with pytest.raises(HTTPException) as exc:
            await _deliver(monkeypatch, db, c)
        assert exc.value.status_code == 409
        monkeypatch.setattr(tenders, "db", db)
        for func in ("_emit_ws", "_notify_user"):
            monkeypatch.setattr(tenders, func, AsyncMock())
        await tenders._process_tick(c)
        row = await db.tender_contracts.find_one({"id": "c"})
        assert row["status"] == "PENDING_FUNDS"
        assert row["funds_gap"] == {"need_city": 100.0, "bonus_city": 20.0, "free_city": 30.0,
                                    "available_city": 50.0, "frozen_city": 200.0, "short_city": 50.0}
        text = tenders._notify_user.await_args_list[0].args[2]
        assert "нужно 100.00" in text and "Залог 200.00" in text and "на 50.00" in text
        monkeypatch.setattr(tenders, "_seller_stats", AsyncMock(return_value={}))
        monkeypatch.setattr(tenders, "_seller_main_business_for", AsyncMock(return_value=None))
        monkeypatch.setattr(tenders, "_compute_seller_free_capacity",
                            AsyncMock(return_value={"daily_production": 0, "free": 0}))
        as_buyer = await tenders.get_contract_details("c", SimpleNamespace(id="b"))
        as_seller = await tenders.get_contract_details("c", SimpleNamespace(id="s"))
        assert as_buyer["funds_gap"]["short_city"] == 50.0
        assert "funds_gap" not in as_seller
        # topped up with bonus → the next tick delivers and clears the gap
        await _set(db, "b", bonus_balance=0.07)
        await tenders._process_tick(await db.tender_contracts.find_one({"id": "c"}, {"_id": 0}))
        row = await db.tender_contracts.find_one({"id": "c"})
        assert row["status"] == "ACTIVE" and row["funds_gap"] is None
    isolated(run)


def test_unreadable_bonus_counts_as_none_and_the_contract_still_goes_pending(monkeypatch):
    from routes import tenders

    async def run(db):
        c = await seed(db)
        await _set(db, "b", balance_ton=0.2, bonus_balance=-0.5)
        monkeypatch.setattr(tenders, "db", db)
        for func in ("_emit_ws", "_notify_user"):
            monkeypatch.setattr(tenders, func, AsyncMock())
        await tenders._process_tick(c)
        row = await db.tender_contracts.find_one({"id": "c"})
        assert row["status"] == "PENDING_FUNDS" and row["funds_gap"]["bonus_city"] == 0
    isolated(run)
