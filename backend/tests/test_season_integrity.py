from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from core import season_market as sm
from test_wallet_commands import isolated
import season as se


def trade(i, a, b, **kwargs):
    return {"id":str(i), "buyer_id":a, "seller_id":b, "tx_type":"market_purchase",
            "status":"completed", "amount_ton":1, "paid_real":0.4, "paid_bonus":0.6,
            "resource_amount":10, "resource_type":"energy",
            "created_at":datetime.now(timezone.utc).isoformat(),
            "season_trade":{"season_id":"s","buy":100,"sell":100,"price_city":100,"risk":None}, **kwargs}


@pytest.mark.parametrize("size",[2,10,1100])
def test_cycle_removes_earlier_edges_even_with_other_points(size):
    trades = [trade(i,str(i),str((i+1)%size)) for i in range(size)]
    points, stats = sm.scores(trades,{str(i):500000 for i in range(size)})
    assert points == {} and stats["cycle"] == size


def test_cap_uses_final_score_and_not_raw_volume():
    points, stats = sm.scores([trade(i,"a","b") for i in range(100)], {"a":9000,"b":9000})
    assert points["a"] == (1000,0,0.1) and points["b"] == (0,1000,0)
    assert stats["limited"] == 2
    trades = [trade(i,"a",str(i)) for i in range(10)]
    assert sm.scores(trades*2,{})[0]["a"] == (40000,0,4)
    assert sm.scores(trades[:9],{})[0]["a"][0] == 0


def test_price_and_funding_constraints():
    rows = [trade("over","a","b",amount_ton=1.31,paid_bonus=0.91),
            trade("low","a","b",amount_ton=0.69,paid_bonus=0.29),
            trade("fake","a","b",paid_real=5), trade("bonus","a","b",paid_real=0,paid_bonus=1),
            trade("hold","a","b",status="pending"),trade("refund","a","b",refunded=True),
            trade("self","a","a"), trade("city","a",sm.CITY)]
    points, stats = sm.scores(rows, {})
    assert points == {"a":(4000,0,0.4)}
    assert stats == {"price":2,"invalid":2,"cancelled":2,"linked":1,"eligible":1}


def test_settlement_refund_and_changed_preview_block_payout():
    async def run(db):
        await se.ensure_indexes(db)
        now = datetime.now(timezone.utc)
        s = dict(se.new_year_template(),id="s",status="published",starts_at=(now-timedelta(days=1)).isoformat(),
                 ends_at=(now+timedelta(days=1)).isoformat(),seed_ton=10,min_points=1)
        await db.seasons.insert_one(dict(s))
        await db.users.insert_many([{"id":"a","balance_ton":0},{"id":"b","balance_ton":0},
                                   {"id":"c","referrerId":"a"},{"id":"d","wallet_address":"w"}])
        await db.market_price_daily.insert_one({"_id":now.date().isoformat(),"version":1,
                                                "prices":{"energy":{"price_city":100}}})
        for i,b in enumerate(["b","c"]):
            tx = trade(i,"a",b)
            del tx["season_trade"]
            await se.on_market(db,tx)
            assert tx["season_trade"]["risk"] == (None if i == 0 else "referral")
            await db.transactions.insert_one(tx)
        await se._inc(db,"s","a",900,"repair",9)
        assert not await db.season_points.count_documents({"market_v2":{"$exists":True}})
        for _ in range(2):
            assert (await sm.rebuild(db,s))["linked"] == 1
            assert (await db.season_points.find_one({"user_id":"a"}))["points"] == 940
        s["ends_at"] = datetime.now(timezone.utc).isoformat()
        await db.seasons.update_one({"id":"s"},{"$set":{"ends_at":s["ends_at"]}})
        preview = await se.final_preview(db,s)
        await se.approve(db,"s",preview["review_id"],"staff")
        await db.transactions.update_one({"id":"0"},{"$set":{"refunded":True}})
        with pytest.raises(HTTPException):
            await se.pay(db,"s","auto")
        assert (await db.users.find_one({"id":"a"}))["balance_ton"] == 0
        row = await db.season_points.find_one({"user_id":"a"})
        assert row["points"] == 900 and row["spent_real_ton"] == pytest.approx(9)
        with pytest.raises(HTTPException):
            await se.approve(db,"s",preview["review_id"],"staff")
        fresh = await se.final_preview(db,s)
        await se.approve(db,"s",fresh["review_id"],"staff")
        await se.pay(db,"s","staff")
        assert (await db.users.find_one({"id":"a"}))["balance_ton"] == 1.5
        with pytest.raises(HTTPException):
            await se.pay(db,"s","staff")
    isolated(run)
