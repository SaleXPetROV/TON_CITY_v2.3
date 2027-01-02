"""The alliance level bonus «market tax −1 p.p.» reaches the real tax of a sale (server._spot_tax_rate).

    cd backend && python -m pytest tests/test_alliance_market_bonus.py -q
"""
import asyncio

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")


def test_market_tax_is_one_point_lower_for_a_level5_alliance(monkeypatch):
    from server_parts import server as srv
    db = mongomock_motor.AsyncMongoMockClient()["mkt"]
    monkeypatch.setattr(srv, "db", db)

    async def go():
        await db.users.insert_many([
            {"id": "member", "alliance_tag": "NWLF", "alliance_effects": {"trade_tax_reduction": 0.01}},
            {"id": "solo"},
        ])
        solo, member = await srv._spot_tax_rate("solo", 1), await srv._spot_tax_rate("member", 1)
        assert member == pytest.approx(solo - 0.01)
        buffs = await srv.get_user_active_buffs_all("member")
        assert any(b["source"] == "alliance" and b["effect"]["type"] == "trade_tax_reduction" for b in buffs)
    asyncio.run(go())
