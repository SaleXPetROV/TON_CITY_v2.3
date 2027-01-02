"""WP4. Every live consumer must use the same physical recipe."""
import asyncio
from types import SimpleNamespace
import pytest
from mongomock_motor import AsyncMongoMockClient
import business_config as bc
from core import production
from fastapi import HTTPException


def test_all_recipes_api_tick_guide_willy():
    from server_parts import server
    from willy.seed import generated
    answers = {item["key"]: item["text"] for item in generated()}
    cfg = production.configuration({}, False)
    assert len(bc.BUSINESS_LEVELS) == len(bc.BUSINESSES) == 21
    async def verify():
        summary = await server.get_economy_config()
        for key in bc.BUSINESSES:
            rows = bc.get_business_config_entry(key)["levels"]
            api = await server.get_business_levels(key)
            assert len(rows) == 10
            for row in rows:
                level = row["level"]
                src = bc.get_consumption_breakdown(key, level)
                recipe = production.recipe_for({"business_type": key, "level": level}, cfg)
                public = api["levels"][level]
                assert recipe["output"] == row["production"] == public["production"]["raw"]
                assert src == row["consumption"] == recipe["inputs"] == public["consumption"]["breakdown"]
                if level == 1:
                    assert summary["businesses"][key]["consumes"] == src
                    for qty in src.values():
                        assert f"({qty} в сутки)" in answers["biz:"+key]
            if key in ("repair_shop", "arena"):
                assert all("profit_ton" in row["consumption"] for row in rows)
    asyncio.run(verify())


@pytest.mark.parametrize("change", [{"water": 22}, {"energy": 0}, {"biomass": -2}, {"biomass": 4.5},
                                    {"biomass": True}, {"biomass": "NaN"}, {}])
def test_bad_admin_recipe_cannot_change_production(change):
    before = bc.get_business_config_entry("helios")
    with pytest.raises(ValueError):
        bc.apply_config_override("helios", production={"1": 999}, consumption={"1": change})
    assert before == bc.get_business_config_entry("helios")


def test_payback_is_owner_only_and_independent_volume_limits_sales(monkeypatch):
    from server_parts import server
    from core import market_price_reference as ref
    import payback
    async def verify():
        db = AsyncMongoMockClient().lab
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_one({"id": "user", "username": "other", "wallet_address": None})
        user = SimpleNamespace(id="user", wallet_address=None)
        for bid, owner in (("x", "other"), ("y", None)):
            await db.businesses.insert_one({"id":bid, "owner":owner})
            with pytest.raises(HTTPException) as exc:
                await server.payback_of_my_business(bid, user)
            assert exc.value.status_code == 404
        first = await payback.for_type(db, "helios", 1, 6.5)
        assert first["market"]["estimated"]
        assert first["scenarios"]["base"]["days"] is None
        volumes = dict(zip(ref.CASES, (0, 60, 110)))
        quotes = {key: {"price_city": bc.RESOURCE_TYPES[key]["base_price"], "estimated": False,
                        "volume_day": volumes, "per_seller_day": volumes} for key in ("biomass", "energy")}
        await db.market_price_daily.insert_one({"_id": ref._day(None).date().isoformat(),
                                               "version": ref.VERSION, "prices": quotes})
        await db.businesses.insert_one({"id":"own","owner":"user","level":1,"business_type":"helios"})
        result = await server.payback_of_my_business("own", user)
        assert not result["market"]["estimated"]
        low, base, high = (result["scenarios"][key] for key in ref.CASES)
        assert low["days"] is None
        assert base["day"]["sold"] == 60 and high["day"]["sold"] == 110
        assert base["day"]["profit_city"] < high["day"]["profit_city"]
    asyncio.run(verify())

def test_no_mixed_recipes_on_startup():
    before = bc.get_consumption_breakdown("arena", 1)
    assert set(before) == {"profit_ton", "scrap"}
    with pytest.raises(ValueError, match="review_recipe_inputs"):
        bc.apply_config_override("arena", consumption={"1": {"vr_experience": before["profit_ton"],
                                                             "scrap": before["scrap"]}})
    assert before == bc.get_consumption_breakdown("arena", 1)


def test_export_conversion_is_idempotent_and_preserves_input():
    from scripts.recipe_migration import convert
    rec = bc.get_consumption_breakdown("repair_shop", 1)
    original = [{"business_type": "repair_shop", "consumption":{"1":{"chips":rec["profit_ton"], "scrap":rec["scrap"]}}}]
    migrated, diff = convert(original)
    assert diff == [("repair_shop","1")]
    assert "chips" in original[0]["consumption"]["1"]
    assert migrated[0]["consumption"]["1"] == {"profit_ton":rec["profit_ton"],"scrap":rec["scrap"]}
    assert convert(migrated) == (migrated, [])
    original[0]["consumption"]["1"]["chips"] = 99
    with pytest.raises(ValueError):
        convert(original)
