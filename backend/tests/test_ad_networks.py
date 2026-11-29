"""Ad networks in one queue (ads.py): RichAds, GigaPub, TADS and a network by its cabinet code next to Monetag and
AdsGram — the queue in /api/ads/config, the admin's checks, views of networks without a server confirmation, the
statistics of every try and «авто-порядок».

    cd backend && python -m pytest tests/test_ad_networks.py -q
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))
from fastapi import HTTPException  # noqa: E402

import ads  # noqa: E402

U = SimpleNamespace(id="u1", username="u1", is_admin=False)


def run(c):
    return asyncio.run(c)


async def world(**cfg):
    db = mongomock_motor.AsyncMongoMockClient()["adnet"]
    await db.users.insert_one({"id": "u1"})
    await db.admin_settings.insert_one({"type": "ads", "enabled": True, "monetag_zone_id": "123", "daily_ads_required": 1,
                                        "min_gap_sec": 0, "postback_secret": "s", "no_ad_rev": 2, **cfg})
    r = ads.create_ads_router(db, lambda: None, lambda: None)
    ep = {(route.path, list(route.methods)[0]): route.endpoint for route in r.routes}
    return db, ep


class Req:
    def __init__(self, country=""):
        self.headers = {"cf-ipcountry": country} if country else {}
        self.client = SimpleNamespace(host="1.2.3.4")


def test_the_queue_has_every_switched_on_network_in_the_admins_order():
    async def go():
        db, ep = await world(richads_enabled=True, richads_pub_id="792361", richads_app_id="1396",
                             gigapub_enabled=True, gigapub_project_id="777", tads_enabled=False, tads_widget_id="5",
                             network_order=["gigapub", "richads", "monetag"])
        cfg = await ep[("/api/ads/config", "GET")]()
        assert cfg["networks"] == ["gigapub", "richads", "monetag"]          # TADS off, AdsGram not set up
        assert cfg["richads"] == {"pub_id": "792361", "app_id": "1396"} and cfg["gigapub"]["project_id"] == "777"
        assert "https://richinfo.co" in cfg["hosts"] and "https://ad.gigapub.tech" in cfg["hosts"]
        assert cfg["load_timeout_ms"] == 3000 and cfg["cooldown_fails"] == 2
        # only a new network on (no Monetag zone): ads still work
        await db.admin_settings.update_one({"type": "ads"}, {"$set": {"monetag_zone_id": ""}})
        assert ads.ads_active(await ads.get_config(db))
        assert (await ep[("/api/ads/config", "GET")]())["networks"] == ["gigapub", "richads"]
    run(go())


def test_the_admin_settings_are_checked():
    async def go():
        db, ep = await world()
        put = ep[("/api/admin/ads", "PUT")]
        for bad in ({"custom_sdk_src": "http://x.com/a.js"}, {"custom_show_fn": "alert(1)"}, {"custom_args": "{bad"}):
            with pytest.raises(HTTPException):
                await put(bad)
        out = await put({"network_order": ["tads", "x", "tads", "Monetag"], "richads_pub_id": "12<script>", "load_timeout_ms": 50,
                         "custom_name": "On<b>ClickA", "custom_sdk_src": "https://ads.example.com/sdk.js",
                         "custom_show_fn": "window.sdk.show", "custom_args": '{"spotId": 5}'})
        assert out["network_order"] == ["tads", "monetag"] and out["richads_pub_id"] == "12script"
        assert out["load_timeout_ms"] == 1000 and out["custom_name"] == "OnbClickA"
    run(go())


def test_a_view_of_a_network_without_server_confirmation_counts_only_while_it_is_on():
    async def go():
        db, ep = await world(verify_postback=True, gigapub_enabled=True, gigapub_project_id="777")
        start, watched = ep[("/api/ads/daily/start", "POST")], ep[("/api/ads/daily/watched", "POST")]
        # Monetag: the app's report alone is not enough (its postback confirms)
        g = await watched({"ymid": (await start(current_user=U))["ymid"], "network": "monetag"}, current_user=U)
        assert not g["ok"] and g["pending"] == 1
        # GigaPub has no server confirmation: the app's report counts — it is switched on
        g = await watched({"ymid": (await start(current_user=U))["ymid"], "network": "gigapub"}, current_user=U)
        assert g["ok"]
        v = await db.ad_views.find_one({"source": "postback", "event": "client_trusted"})
        assert v["network"] == "gigapub" and v["purpose"] == "daily"
        # a network that is switched off can't be claimed to skip the confirmation
        await db.ad_views.delete_many({})
        g = await watched({"ymid": (await start(current_user=U))["ymid"], "network": "richads"}, current_user=U)
        assert not g["ok"]
    run(go())


def test_statistics_of_every_try_and_the_auto_order():
    async def go():
        db, ep = await world(richads_enabled=True, richads_pub_id="1", richads_app_id="2", auto_order=True,
                             network_order=["monetag", "richads"])
        tele = ep[("/api/ads/telemetry", "POST")]
        ev = [{"network": "monetag", "status": "no_fill", "load_ms": 2000, "placement": "arcade"}] * 15 + \
             [{"network": "monetag", "status": "shown", "load_ms": 1500}] * 5 + \
             [{"network": "bogus", "status": "shown"}, {"network": "richads", "status": "weird"}, "x"]
        res = await tele(Req("DE"), {"events": ev}, current_user=U)
        assert res["stored"] == 20                                   # at most 20 per call; bad items dropped
        await tele(Req("DE"), {"events": [{"network": "monetag", "status": "no_fill"}] * 15}, current_user=U)
        await tele(Req("DE"), {"events": [{"network": "richads", "status": "shown", "load_ms": 800}] * 20}, current_user=U)
        await tele(Req("DE"), {"events": [{"network": "richads", "status": "shown", "load_ms": 900}] * 15}, current_user=U)
        st = await ads.network_stats(db, 7)
        by = {r["network"]: r for r in st["rows"]}
        assert by["monetag"]["tries"] == 35 and by["monetag"]["shown"] == 5 and by["monetag"]["fill_rate"] == pytest.approx(14.3)
        assert by["richads"]["fill_rate"] == 100.0 and 800 <= by["richads"]["avg_load_ms"] <= 900
        assert st["countries"][0]["country"] == "DE"
        ads._rank_cache.update(at=0.0, order=None)
        cfg = await ep[("/api/ads/config", "GET")]()
        assert cfg["networks"] == ["richads", "monetag"]           # the better fill rate first
    run(go())


def test_arcade_reward_is_unlocked_by_a_trusted_network_view():
    async def go():
        import arcade
        db, _ = await world(verify_postback=True, richads_enabled=True, richads_pub_id="1", richads_app_id="2")
        await db.admin_settings.insert_one({"type": "arcade", "enabled": True})
        rid = "rw1"
        await db.arcade_rewards.insert_one({"id": rid, "user_id": "u1", "status": "pending", "xp_total": 20, "xp_unlocked": 0,
                                            "xp_credited": 0, "shares": [100], "ads_confirmed": 0, "day": arcade._day(),
                                            "created_at": arcade._now().isoformat(),
                                            "expires_at": (arcade._now() + timedelta(hours=1)).isoformat()})
        await db.ad_sessions.insert_one({"ymid": "u1.a1", "user_id": "u1", "purpose": "arcade", "ref": rid, "day": arcade._day()})
        r = arcade.create_arcade_router(db, lambda: U, lambda: None)
        ep = {(route.path, list(route.methods)[0]): route.endpoint for route in r.routes}
        out = await ep[("/api/arcade/reward/{rid}/ad/watched", "POST")](rid, {"ymid": "u1.a1", "network": "richads"}, current_user=U)
        assert out["status"] == "done" and out["xp_unlocked"] == 20
    run(go())
