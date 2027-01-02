import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import HTTPException
import pytest

from core import market_commit as market
from test_wallet_commands import isolated


def listing(key="L", seller="s", amount=10):
    return {"id":key,"status":"active","resource_type":"energy","seller_id":seller,
            "price_per_unit":0.003,"amount":amount,"created_at":"2026-12-17T00:00:00+00:00"}


def test_parallel_listings_cannot_create_stock_and_unsupported_prices_do_not_reserve_it():
    async def run(db):
        await db.users.insert_one({"id":"s","resources":{"energy":10}})
        for price in (0,-1,0.0001,0.010,float("inf"),float("nan")):
            with pytest.raises(HTTPException):
                await market.validate_price(db,"energy",price)
        await market.validate_price(db,"energy",0.003)
        attempts = await asyncio.gather(*(market.list_stock(db,listing(str(i)),50)
                                          for i in range(20)),return_exceptions=True)
        assert attempts.count(None) == 1
        assert sum(isinstance(e,HTTPException) and e.status_code == 409 for e in attempts) == 19
        assert (await db.users.find_one({}))["resources"]["energy"] == 0
        assert await db.market_listings.count_documents({}) == 1
    isolated(run)


def test_late_failure_restores_both_wallets_stock_and_receipt(monkeypatch):
    async def run(db):
        await db.market_listings.insert_one(listing())
        buyer = {"id":"a","balance_ton":0.012,"bonus_balance":0.018}
        await db.users.insert_many([dict(buyer),{"id":"s","balance_ton":0,"bonus_balance":0}])
        real = market.credit_proceeds
        async def fail(*args,**kw):
            await real(*args,**kw)
            raise RuntimeError("after seller credit")
        monkeypatch.setattr(market,"credit_proceeds",fail)
        with pytest.raises(RuntimeError,match="seller credit"):
            await market.purchase(db,"buy",listing(),buyer,10,0.03,0.027,False,None)
        assert (await db.market_listings.find_one({}))["amount"] == 10
        assert (await db.users.find_one({"id":"a"},{"_id":0})) == buyer
        seller = await db.users.find_one({"id":"s"})
        assert seller["balance_ton"] == seller["bonus_balance"] == 0
        assert not await db.transactions.count_documents({})
        assert not await db.resource_transactions.count_documents({})
    isolated(run)


@pytest.mark.parametrize("cash",[0,0.012,0.03])
def test_round_trip_does_not_create_cash_and_same_key_is_safe(cash):
    async def run(db):
        buyer = {"id":"a","balance_ton":cash,"bonus_balance":round(0.03-cash,6)}
        await db.users.insert_many([dict(buyer),{"id":"s","balance_ton":0,"bonus_balance":0}])
        await db.market_listings.insert_one(listing(amount=30))
        results = await asyncio.gather(*(market.purchase(db,"op",listing(amount=30),buyer,10,0.03,0.027,False,None)
                                         for _ in range(20)))
        assert all(r[0] == results[0][0] for r in results)
        assert sum(r[1] is not None for r in results) == 1
        assert (await db.market_listings.find_one({}))["amount"] == 20
        assert await db.transactions.count_documents({}) == 1
        with pytest.raises(HTTPException):
            await market.previous(db,"op","L",20)
        second = dict(listing("R","a"),price_per_unit=0.0027)
        await market.list_stock(db,second,3)
        back = await db.users.find_one({"id":"s"})
        await market.purchase(db,"reverse",second,back,10,0.027,0.0243,False,None)
        users = await db.users.find({}).to_list(2)
        assert sum(u["balance_ton"] for u in users) == pytest.approx(cash*0.81)
        assert sum(u["bonus_balance"] for u in users) == pytest.approx((0.03-cash)*0.81)
    isolated(run)


def test_api_resends_receipt_and_suppresses_duplicate_side_effects(monkeypatch):
    from server_parts import server
    import core.sale_notify
    async def run(db):
        monkeypatch.setattr(server,"db",db)
        monkeypatch.setattr(server,"_get_buyer_free_warehouse",AsyncMock(return_value=1000))
        fire = Mock()
        monkeypatch.setattr(server.quest_engine,"fire_sale",fire)
        monkeypatch.setattr(core.sale_notify,"notify_sale",AsyncMock())
        await db.users.insert_many([{"id":"a","balance_ton":2,"bonus_balance":0.02},{"id":"s"}])
        await db.businesses.insert_many([{"id":u,"level":1,"owner":u} for u in "as"])
        await db.market_listings.insert_one(listing(amount=30))
        req = server.BuyFromMarketRequest(listing_id="L",amount=10,request_id="try-1")
        user = SimpleNamespace(id="a",wallet_address=None)
        result = await asyncio.gather(*(server.buy_from_market(req,user) for _ in range(20)))
        assert all(r["operation_id"] == result[0]["operation_id"] for r in result)
        again = await server.buy_from_market(req,user)
        assert again["post_sale"] == "processed"
        assert fire.call_count == 1
        assert await db.transactions.count_documents({"tx_type":"market_purchase"}) == 1
        assert (await db.users.find_one({"id":"a"}))["resources"]["energy"] == 10
    isolated(run)


def test_city_never_pays_real_for_goods(monkeypatch):
    """Owner's rule (20 Dec 2026): everything the City buys is paid in bonus; asking for a real payout is refused."""
    from server_parts import server
    from fastapi import HTTPException

    async def run(db):
        monkeypatch.setattr(server,"db",db)
        await db.users.insert_one({"id":"s","balance_ton":0,"bonus_balance":0})
        with pytest.raises(HTTPException) as e:
            await server._admin_buyout_apply_sale(listing(),10,"CITY","test",payout="real",
                                                   city_market=True,skip_listing_update=True)
        assert e.value.status_code == 422
        assert (await db.users.find_one({"id":"s"}))["balance_ton"] == 0
    isolated(run)


@pytest.mark.parametrize("balance",["bonus"])
def test_city_selected_asset_is_preserved_in_wallet_and_fee(monkeypatch, balance):
    from server_parts import server
    import core.sale_notify
    async def run(db):
        monkeypatch.setattr(server,"db",db)
        monkeypatch.setattr(server.quest_engine,"fire_sale",Mock())
        monkeypatch.setattr(core.sale_notify,"notify_sale",AsyncMock())
        await db.users.insert_one({"id":"s","balance_ton":0,"bonus_balance":0})
        await server._admin_buyout_apply_sale(listing(),10,"CITY","test",payout=balance,
                                               city_market=True,skip_listing_update=True)
        tx = await db.transactions.find_one({"tx_type":"market_purchase"})
        seller = await db.users.find_one({"id":"s"})
        other = "real" if balance == "bonus" else "bonus"
        assert tx["to_balance"] == balance
        assert tx["seller_"+other] == tx["tax_"+other] == 0
        assert tx["seller_"+balance] + tx["tax_"+balance] == pytest.approx(0.03)
        assert seller["balance_ton"] == tx["seller_real"]
        assert seller["bonus_balance"] == tx["seller_bonus"]
    isolated(run)
