"""Rewarded ads (Monetag) before the daily login bonus.

The player presses «Забрать» → watches N ads (default 2) → the bonus is credited.

  GET  /api/ads/config                     public: enabled, zone id, how many ads, min gap
  POST /api/ads/daily/start                a new ad show: returns its ymid = "<user id>.<nonce>"
  POST /api/ads/daily/watched              the app reports one finished ad (Monetag SDK promise resolved)
  GET  /api/ads/daily/gate                 light progress poll {required, watched, ok, pending}
  POST /api/ads/client-error               the app reports why an ad failed (Empty feed / Timeout / ...)
  GET  /api/ads/monetag/postback           Monetag server-to-server postback (?ymid=…&event=…&reward=…&secret=…)
  GET/PUT /api/admin/ads                   settings (admin)

The same ymid / postback mechanics serve the Arcade (arcade.py): its ad sessions carry purpose "arcade" and
`ref` = the reward id, and the postback stores both on the view.

ymid: Monetag only passes back what the app gave to show_XXX({ymid}). The app asks the server for a fresh
ymid before every show ("<user id>.<nonce>", only letters/digits/-/./_ as Monetag requires), so every
show is counted once: the postback is matched by ymid, retries and the extra «click» postback of the
same show do not count again.

With «verify_postback» on, only views confirmed by Monetag's postback count (the client report alone is not
trusted). Without it the client's report counts, limited by a minimum gap between two ads. With
«require_valued» on, only shows Monetag marked as `valued` (paid) count.
"""
from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request

DEFAULTS = {"enabled": False, "monetag_zone_id": "", "daily_ads_required": 2, "min_gap_sec": 8,
            "verify_postback": False, "postback_secret": "", "require_valued": False,
            # the SDK tag copied from the Monetag cabinet (admin → «Данные» → «Monetag»), and what was parsed from it
            "sdk_tag": "", "sdk_src": "", "sdk_fn": "",
            # AdsGram (ads made for Telegram Mini Apps) as a second network: block id from partner.adsgram.ai;
            # order: which network is tried first — the other one is used when the first has no ad («no fill»)
            "adsgram_enabled": False, "adsgram_block_id": "", "ads_order": "monetag_first",
            # no ad for this player right now (empty feed, timeout, the network failed to load): after this many tries
            # the daily bonus is given without the ad — a player is never stuck because the network has nothing to show
            "no_ad_skip": True, "no_ad_attempts": 1,
            # ── more networks (admin → «Реклама» → «Рекламные сети»); every one takes part in the same queue of shows
            "richads_enabled": False, "richads_pub_id": "", "richads_app_id": "",
            "gigapub_enabled": False, "gigapub_project_id": "",
            "tads_enabled": False, "tads_widget_id": "",
            # a network whose code comes from its cabinet (OnClickA, …): the SDK script + the global show function
            # (called with `custom_args`, must return a promise: resolved = the ad was watched)
            "custom_enabled": False, "custom_name": "OnClickA", "custom_sdk_src": "", "custom_show_fn": "", "custom_args": "",
            # the queue: the order networks are tried in (the next one on «no ad» / an error / a slow load)
            "network_order": [],
            "load_timeout_ms": 3000,     # a network's SDK must load within this time, else the next network
            "cooldown_fails": 2,         # failures in a row in one session → the network is skipped for…
            "cooldown_min": 4,           # …this many minutes
            "warm_delay_ms": 1000,       # SDKs are loaded in the background this long after the app opened
            "auto_order": False}         # order the networks by their fill rate / speed of the last 3 days
# what counts as «there was no ad» (closing the ad is the player's choice — it never counts)
NO_AD_CODES = ("no_fill", "timeout", "sdk", "failed", "csp", "stuck")
# «stuck»: the ad window never loaded and the player pressed «Не загружается — получить без рекламы»; counted only when
# the show was started at least this long ago (the button appears after the same time in the app)
STUCK_MIN_SEC = 12
ADS_ORDERS = ("monetag_first", "adsgram_first", "monetag", "adsgram")
NETWORKS = ("adsgram", "monetag", "richads", "gigapub", "custom", "tads")
# networks with no server-to-server confirmation of a view: the app's report is what counts (only while the admin has
# the network switched on); Monetag (postback) and AdsGram (Reward URL) are confirmed by their servers
NO_S2S = ("richads", "gigapub", "custom", "tads")
TELEMETRY_STATUSES = ("shown", "no_fill", "timeout", "sdk", "failed", "skipped", "cooldown")
SDK_HOSTS = {"adsgram": "https://sad.adsgram.ai", "monetag": "https://libtl.com", "richads": "https://richinfo.co",
             "gigapub": "https://ad.gigapub.tech", "tads": "https://w.tads.me"}

DEFAULT_SDK_SRC = "https://libtl.com/sdk.js"
_ATTR = r"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))"""


def _attr(tag: str, name: str) -> str:
    m = re.search(_ATTR.format(name=re.escape(name)), tag, re.I)
    return (m.group(1) or m.group(2) or m.group(3) or "").strip() if m else ""


def parse_sdk_tag(tag: str) -> Dict[str, str]:
    """`<script src='//libtl.com/sdk.js' data-zone='10012345' data-sdk='show_10012345'></script>` →
    {sdk_src, monetag_zone_id, sdk_fn}. Raises ValueError with a Russian message for the admin."""
    tag = (tag or "").strip()
    if "<script" not in tag.lower():
        raise ValueError("Вставьте тег целиком: <script src=… data-zone=… data-sdk=…></script>")
    src = _attr(tag, "src")
    if src.startswith("//"):
        src = "https:" + src
    if not re.match(r"^https://[A-Za-z0-9.-]+(/[^\s\"'<>]*)?$", src):
        raise ValueError("В теге нет адреса SDK (src=https://…)")
    zone = "".join(ch for ch in _attr(tag, "data-zone") if ch.isdigit())
    if not zone:
        raise ValueError("В теге нет номера зоны (data-zone)")
    fn = _attr(tag, "data-sdk") or f"show_{zone}"
    if not re.match(r"^[A-Za-z_$][A-Za-z0-9_$]{0,63}$", fn):
        raise ValueError("Неверное имя функции в data-sdk")
    return {"sdk_src": src, "monetag_zone_id": zone, "sdk_fn": fn}


def _now():
    return datetime.now(timezone.utc)


def _day() -> str:
    from core.timeutil import msk_today_str
    return msk_today_str()


async def get_config(db) -> Dict[str, Any]:
    d = await db.admin_settings.find_one({"type": "ads"}, {"_id": 0}) or {}
    cfg = {**DEFAULTS, **{k: v for k, v in d.items() if k in DEFAULTS}}
    # one-time (rev 2): a single try with no ad is enough for the daily bonus (it was 2 — players were stuck)
    if int(d.get("no_ad_rev") or 0) < 2:
        cfg["no_ad_attempts"], cfg["no_ad_skip"] = 1, True
        await db.admin_settings.update_one({"type": "ads"}, {"$set": {"type": "ads", "no_ad_attempts": 1, "no_ad_skip": True,
                                                                      "no_ad_rev": 2}}, upsert=True)
    if not cfg["postback_secret"]:
        cfg["postback_secret"] = secrets.token_urlsafe(16)
        await db.admin_settings.update_one({"type": "ads"}, {"$set": {"type": "ads", "postback_secret": cfg["postback_secret"]}}, upsert=True)
    return cfg


def monetag_on(cfg) -> bool:
    return bool(str(cfg.get("monetag_zone_id") or "").strip()) and cfg.get("ads_order") != "adsgram"


def adsgram_on(cfg) -> bool:
    return bool(cfg.get("adsgram_enabled")) and bool(str(cfg.get("adsgram_block_id") or "").strip()) and cfg.get("ads_order") != "monetag"


def network_on(cfg, n: str) -> bool:
    g = lambda k: str(cfg.get(k) or "").strip()      # noqa: E731
    if n == "monetag":
        return monetag_on(cfg)
    if n == "adsgram":
        return adsgram_on(cfg)
    if n == "richads":
        return bool(cfg.get("richads_enabled")) and bool(g("richads_pub_id")) and bool(g("richads_app_id"))
    if n == "gigapub":
        return bool(cfg.get("gigapub_enabled")) and bool(g("gigapub_project_id"))
    if n == "tads":
        return bool(cfg.get("tads_enabled")) and bool(g("tads_widget_id"))
    if n == "custom":
        return bool(cfg.get("custom_enabled")) and bool(g("custom_sdk_src")) and bool(g("custom_show_fn"))
    return False


def network_order(cfg) -> list:
    """The admin's queue; without one — the old Monetag / AdsGram order, then the other networks."""
    order = [n for n in (cfg.get("network_order") or []) if n in NETWORKS]
    if not order:
        order = ["adsgram", "monetag"] if cfg.get("ads_order") in ("adsgram_first", "adsgram") else ["monetag", "adsgram"]
    order += [n for n in NETWORKS if n not in order]
    return order


def active_networks(cfg) -> list:
    return [n for n in network_order(cfg) if network_on(cfg, n)]


def ads_active(cfg) -> bool:
    """Ads are shown when they are switched on and at least one network is set up."""
    return bool(cfg.get("enabled")) and bool(active_networks(cfg)) and int(cfg.get("daily_ads_required") or 0) > 0


async def trust_client_view(db, cfg, uid: str, ymid: str, purpose: str, network: str, reward: str = "",
                            ref: str = "") -> bool:
    """A view reported by the app from a network that sends no server confirmation (NO_S2S) counts as confirmed — only
    when the admin has that network switched on, and with «проверять постбек» on (otherwise the client view counts
    anyway). Recorded once per show (ymid) as source «postback», event «client_trusted»."""
    if not cfg.get("verify_postback") or network not in NO_S2S or not network_on(cfg, network) or not ymid:
        return False
    if await db.ad_views.find_one({"ymid": ymid, "source": "postback"}, {"_id": 0, "id": 1}):
        return False
    await db.ad_views.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "day": _day(), "purpose": purpose,
                                  "source": "postback", "event": "client_trusted", "network": network, "ymid": ymid,
                                  "reward": reward or "valued", "created_at": _now().isoformat(), **({"ref": ref} if ref else {})})
    if purpose == "offer":
        import offers as _offers
        await _offers.on_confirmed_view(db, uid, ymid, reward or "valued")
    return True


def clean_network(v) -> str:
    v = str(v or "").strip().lower()
    return v if v in NETWORKS else ""


_rank_cache: Dict[str, Any] = {"at": 0.0, "order": None}
_tele_idx = {"done": False}


async def ranked_networks(db, cfg) -> list:
    """«Авто-порядок»: the switched-on networks by their last 3 days — fill rate first, then the load time
    (a network with fewer than 30 tries keeps its place from the admin's queue). Cached for 10 minutes."""
    import time
    nets = active_networks(cfg)
    if not cfg.get("auto_order") or len(nets) < 2:
        return nets
    if _rank_cache["order"] is not None and time.monotonic() - _rank_cache["at"] < 600 and set(_rank_cache["order"]) == set(nets):
        return _rank_cache["order"]
    stats = await network_stats(db, 3)
    by = {x["network"]: x for x in stats["rows"]}

    def key(n):
        x = by.get(n) or {}
        if (x.get("tries") or 0) < 30:
            return (0, nets.index(n), 0)
        return (1, -(x.get("fill_rate") or 0), x.get("avg_load_ms") or 99999)
    known = sorted([n for n in nets if (by.get(n) or {}).get("tries", 0) >= 30], key=key)
    order = known + [n for n in nets if n not in known]
    _rank_cache.update(at=time.monotonic(), order=order)
    return order


async def network_stats(db, days: int = 7) -> Dict[str, Any]:
    """Per network for the admin: tries, shown, no ad, slow / not loaded, errors, closed by the player, fill rate,
    average load time; and the top countries."""
    since = (_now() - timedelta(days=max(1, int(days)))).isoformat()
    rows: Dict[str, Dict[str, Any]] = {}
    async for x in db.ad_telemetry.aggregate([
            {"$match": {"created_at": {"$gte": since}}},
            {"$group": {"_id": {"n": "$network", "s": "$status"}, "c": {"$sum": 1}, "ms": {"$avg": "$load_ms"}}}]):
        n, st = x["_id"].get("n"), x["_id"].get("s")
        r = rows.setdefault(n, {"network": n, "tries": 0, "shown": 0, "no_fill": 0, "timeout": 0, "sdk": 0, "failed": 0,
                                "skipped": 0, "cooldown": 0, "_ms": [], })
        r[st] = r.get(st, 0) + int(x["c"])
        if st != "cooldown":
            r["tries"] += int(x["c"])
        if st == "shown" and x.get("ms") is not None:
            r["_ms"].append((float(x["ms"]), int(x["c"])))
    out = []
    for r in rows.values():
        ms = r.pop("_ms")
        tot = sum(c for _, c in ms)
        r["avg_load_ms"] = round(sum(m * c for m, c in ms) / tot) if tot else None
        r["fill_rate"] = round(100.0 * r["shown"] / r["tries"], 1) if r["tries"] else 0.0
        out.append(r)
    out.sort(key=lambda r: -r["tries"])
    countries = []
    async for x in db.ad_telemetry.aggregate([
            {"$match": {"created_at": {"$gte": since}, "country": {"$nin": [None, ""]}}},
            {"$group": {"_id": {"c": "$country", "n": "$network"}, "tries": {"$sum": 1},
                        "shown": {"$sum": {"$cond": [{"$eq": ["$status", "shown"]}, 1, 0]}}}},
            {"$sort": {"tries": -1}}, {"$limit": 40}]):
        countries.append({"country": x["_id"]["c"], "network": x["_id"]["n"], "tries": x["tries"], "shown": x["shown"],
                          "fill_rate": round(100.0 * x["shown"] / x["tries"], 1) if x["tries"] else 0.0})
    return {"days": int(days), "rows": out, "countries": countries}


async def watched_today(db, uid: str, cfg=None) -> int:
    cfg = cfg or await get_config(db)
    q: Dict[str, Any] = {"user_id": uid, "day": _day(), "purpose": "daily",
                         "source": "postback" if cfg.get("verify_postback") else "client"}
    if cfg.get("require_valued"):
        q["reward"] = {"$ne": "non_valued"}          # "valued", or unknown (zone without reward postback)
    return await db.ad_views.count_documents(q)


def _ymid_ok(v: str) -> bool:
    return bool(re.match(r"^[A-Za-z0-9._-]{1,120}$", v or ""))


def _uid_from_ymid(ymid: str) -> str:
    # "<uid>.<nonce>" (current) · "<uid>:<x>" or plain "<uid>" (older builds)
    return re.split(r"[.:]", ymid or "", maxsplit=1)[0]


async def misses_today(db, uid: str) -> int:
    """Daily-bonus ad shows that had no ad today (each counted once, by its ymid)."""
    return len(await db.ad_misses.distinct("ymid", {"user_id": uid, "day": _day(), "purpose": "daily"}))


async def daily_gate(db, uid: str) -> Dict[str, Any]:
    """{required, watched, ok} for the daily login bonus.
    ok also when the player tried `no_ad_attempts` times today and the network had no ad for them (skipped=True)."""
    cfg = await get_config(db)
    if not ads_active(cfg):
        return {"required": 0, "watched": 0, "ok": True}
    req = int(cfg["daily_ads_required"])
    w = await watched_today(db, uid, cfg)
    out = {"required": req, "watched": min(w, req), "ok": w >= req}
    if cfg.get("no_ad_skip", True):
        need = max(1, int(cfg.get("no_ad_attempts") or 2))
        m = await misses_today(db, uid)
        out.update({"misses": min(m, need), "misses_needed": need})
        if not out["ok"] and m >= need:
            out.update({"ok": True, "skipped": True})
    return out


ADSGRAM_PAUSE_MIN = 120


async def adsgram_paused_until(db) -> str:
    """AdsGram answered «Block … is not active» (the block is on moderation / switched off) — until this time players
    are not sent to AdsGram at all: they get Monetag straight away and never see AdsGram's error window."""
    d = await db.admin_settings.find_one({"type": "ads_runtime"}, {"_id": 0, "adsgram_paused_until": 1}) or {}
    until = d.get("adsgram_paused_until") or ""
    return until if until and until > _now().isoformat() else ""


def create_ads_router(db, get_current_user, get_current_admin) -> APIRouter:
    r = APIRouter()

    @r.get("/api/ads/config")
    async def config():
        cfg = await get_config(db)
        zone = str(cfg["monetag_zone_id"] or "")
        return {"enabled": ads_active(cfg), "zone_id": zone, "daily_ads_required": int(cfg["daily_ads_required"]),
                "sdk_src": cfg.get("sdk_src") or DEFAULT_SDK_SRC, "sdk_fn": cfg.get("sdk_fn") or (f"show_{zone}" if zone else ""),
                "min_gap_sec": int(cfg["min_gap_sec"]), "verify_postback": bool(cfg["verify_postback"]),
                "monetag": monetag_on(cfg),
                "adsgram": {"enabled": adsgram_on(cfg) and not await adsgram_paused_until(db),
                            "block_id": str(cfg.get("adsgram_block_id") or "")},
                "order": cfg.get("ads_order") or "monetag_first",
                # the queue of every switched-on network (the app tries them in this order) and their parameters
                "networks": [n for n in await ranked_networks(db, cfg)
                             if n != "adsgram" or not await adsgram_paused_until(db)],
                "richads": {"pub_id": str(cfg.get("richads_pub_id") or ""), "app_id": str(cfg.get("richads_app_id") or "")},
                "gigapub": {"project_id": str(cfg.get("gigapub_project_id") or "")},
                "tads": {"widget_id": str(cfg.get("tads_widget_id") or "")},
                "custom": {"name": str(cfg.get("custom_name") or "Сеть"), "sdk_src": str(cfg.get("custom_sdk_src") or ""),
                           "show_fn": str(cfg.get("custom_show_fn") or ""), "args": str(cfg.get("custom_args") or "")},
                "load_timeout_ms": int(cfg.get("load_timeout_ms") or 3000), "cooldown_fails": int(cfg.get("cooldown_fails") or 2),
                "cooldown_min": int(cfg.get("cooldown_min") or 4), "warm_delay_ms": int(cfg.get("warm_delay_ms") or 1000),
                "hosts": [SDK_HOSTS[n] for n in active_networks(cfg) if n in SDK_HOSTS] +
                         ([re.match(r"^https://[^/]+", str(cfg.get("custom_sdk_src") or "")).group(0)]
                          if network_on(cfg, "custom") and re.match(r"^https://[^/]+", str(cfg.get("custom_sdk_src") or "")) else [])}

    @r.post("/api/ads/telemetry")
    async def telemetry(request: Request, body: Dict[str, Any] = None, current_user=Depends(get_current_user)):
        """How each ad try went on the player's device: [{network, status, load_ms, placement}] (up to 20 a call,
        500 a day per player). Feeds the admin's fill-rate table and «авто-порядок» of the networks."""
        items = (body or {}).get("events") or []
        if not isinstance(items, list):
            return {"ok": False}
        uid = current_user.id
        if await db.ad_telemetry.count_documents({"user_id": uid, "day": _day()}) >= 500:
            return {"ok": True, "stored": 0}
        if not _tele_idx["done"]:
            _tele_idx["done"] = True
            try:
                await db.ad_telemetry.create_index([("created_at", -1)])
                await db.ad_telemetry.create_index([("user_id", 1), ("day", 1)])
            except Exception:
                pass
        cc = re.sub(r"[^A-Z]", "", str(request.headers.get("cf-ipcountry") or "").upper())[:2]
        docs = []
        for it in items[:20]:
            if not isinstance(it, dict):
                continue
            n, st = clean_network(it.get("network")), str(it.get("status") or "")
            if not n or st not in TELEMETRY_STATUSES:
                continue
            try:
                ms = max(0, min(600000, int(float(it.get("load_ms") or 0))))
            except (TypeError, ValueError):
                ms = 0
            docs.append({"user_id": uid, "day": _day(), "network": n, "status": st, "load_ms": ms,
                         "placement": re.sub(r"[^a-z_]", "", str(it.get("placement") or "").lower())[:24],
                         "country": cc, "created_at": _now().isoformat()})
        if docs:
            await db.ad_telemetry.insert_many(docs)
        return {"ok": True, "stored": len(docs)}

    @r.get("/api/admin/ads/network-stats")
    async def admin_network_stats(days: int = 7, _=Depends(get_current_admin)):
        cfg = await get_config(db)
        out = await network_stats(db, max(1, min(90, int(days))))
        out["order_now"] = await ranked_networks(db, cfg)
        out["active"] = active_networks(cfg)
        return out

    @r.post("/api/ads/adsgram-inactive")
    async def adsgram_inactive(body: Dict[str, Any] = None, current_user=Depends(get_current_user)):
        """The app saw AdsGram answer «Block … is not active»: AdsGram is skipped for everybody for 2 hours
        (the next players get Monetag at once instead of AdsGram's error window). Only that exact answer counts."""
        desc = str((body or {}).get("description") or "")
        if not re.search(r"not active|moderation", desc, re.I):
            return {"ok": False}
        until = (_now() + timedelta(minutes=ADSGRAM_PAUSE_MIN)).isoformat()
        await db.admin_settings.update_one({"type": "ads_runtime"}, {"$set": {
            "type": "ads_runtime", "adsgram_paused_until": until, "adsgram_paused_reason": desc[:200],
            "adsgram_paused_at": _now().isoformat()}}, upsert=True)
        return {"ok": True, "paused_until": until}

    async def _gate_with_pending(uid: str, cfg) -> Dict[str, Any]:
        g = await daily_gate(db, uid)
        if cfg.get("verify_postback") and not g["ok"]:
            # shows the app reported today that Monetag has not confirmed yet
            client = await db.ad_views.distinct("ymid", {"user_id": uid, "day": _day(), "purpose": "daily", "source": "client"})
            conf = await db.ad_views.distinct("ymid", {"user_id": uid, "day": _day(), "purpose": "daily", "source": "postback"})
            g["pending"] = len([y for y in client if y and y not in set(conf)])
        else:
            g["pending"] = 0
        return g

    @r.post("/api/ads/daily/start")
    async def start(current_user=Depends(get_current_user)):
        """A fresh ymid for the next show (the app passes it to show_XXX and Monetag returns it in the postback)."""
        ymid = f"{current_user.id}.{secrets.token_hex(5)}"
        await db.ad_sessions.insert_one({"ymid": ymid, "user_id": current_user.id, "day": _day(), "purpose": "daily",
                                         "created_at": _now().isoformat()})
        return {"ymid": ymid, "request_var": "daily_bonus"}

    @r.get("/api/ads/daily/gate")
    async def gate(current_user=Depends(get_current_user)):
        cfg = await get_config(db)
        if not ads_active(cfg):
            return {"required": 0, "watched": 0, "ok": True, "pending": 0}
        return await _gate_with_pending(current_user.id, cfg)

    @r.post("/api/ads/daily/watched")
    async def watched(body: Dict[str, Any] = None, current_user=Depends(get_current_user)):
        body = body or {}
        cfg = await get_config(db)
        if not ads_active(cfg):
            return {"required": 0, "watched": 0, "ok": True, "pending": 0}
        uid = current_user.id
        ymid = str(body.get("ymid") or "")
        if not _ymid_ok(ymid) or _uid_from_ymid(ymid) != uid:
            ymid = f"{uid}.c{secrets.token_hex(4)}"         # an old app build without /start
        reward = str(body.get("reward_event_type") or "").lower()
        reward = reward if reward in ("valued", "non_valued") else ""
        if await db.ad_views.find_one({"ymid": ymid, "source": "client"}, {"_id": 0, "id": 1}):
            return await _gate_with_pending(uid, cfg)       # the same show reported twice
        req = int(cfg["daily_ads_required"])
        if await db.ad_views.count_documents({"user_id": uid, "day": _day(), "purpose": "daily", "source": "client"}) >= req * 3:
            return await _gate_with_pending(uid, cfg)
        last = await db.ad_views.find({"user_id": uid, "purpose": "daily", "source": "client"}, {"_id": 0, "created_at": 1}) \
            .sort("created_at", -1).limit(1).to_list(1)
        if last:
            gap = (_now() - datetime.fromisoformat(last[0]["created_at"])).total_seconds()
            if gap < int(cfg["min_gap_sec"]):
                raise HTTPException(status_code=429, detail="ad_too_fast")
        net = clean_network(body.get("network"))
        await db.ad_views.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "day": _day(), "purpose": "daily",
                                      "source": "client", "ymid": ymid, "reward": reward, "network": net,
                                      "created_at": _now().isoformat()})
        await trust_client_view(db, cfg, uid, ymid, "daily", net, reward)
        return await _gate_with_pending(uid, cfg)

    @r.post("/api/ads/daily/no-ad")
    async def no_ad(body: Dict[str, Any] = None, current_user=Depends(get_current_user)):
        """The app tried to show a daily-bonus ad and the network had none (empty feed, timeout, failed to load).
        Counted once per show (its ymid, issued by /daily/start today); after `no_ad_attempts` such tries the bonus
        is given without the ad. Closing the ad («skipped») never counts."""
        body = body or {}
        cfg = await get_config(db)
        if not ads_active(cfg):
            return {"required": 0, "watched": 0, "ok": True, "pending": 0}
        uid = current_user.id
        code = re.sub(r"[^a-z_]", "", str(body.get("code") or "").lower())[:20]
        msg = re.sub(r"[^\w .:/-]", "", str(body.get("message") or code or "unknown"))[:80] or "unknown"
        await db.ad_errors.insert_one({"user_id": uid, "day": _day(), "message": f"daily:{msg}", "created_at": _now().isoformat()})
        ymid = str(body.get("ymid") or "")
        counted = False
        if cfg.get("no_ad_skip", True) and code in NO_AD_CODES and _ymid_ok(ymid) and _uid_from_ymid(ymid) == uid:
            sess = await db.ad_sessions.find_one({"ymid": ymid, "user_id": uid, "day": _day(), "purpose": "daily"},
                                                 {"_id": 0, "ymid": 1, "created_at": 1})
            if sess and code == "stuck":
                try:
                    age = (_now() - datetime.fromisoformat(sess["created_at"])).total_seconds()
                except Exception:
                    age = 0
                if age < STUCK_MIN_SEC:
                    sess = None
            shown = await db.ad_views.find_one({"ymid": ymid}, {"_id": 0, "id": 1})
            if sess and not shown and not await db.ad_misses.find_one({"ymid": ymid}, {"_id": 0, "ymid": 1}):
                last = await db.ad_misses.find({"user_id": uid, "day": _day(), "purpose": "daily"}, {"_id": 0, "created_at": 1}) \
                    .sort("created_at", -1).limit(1).to_list(1)
                gap_ok = not last or (_now() - datetime.fromisoformat(last[0]["created_at"])).total_seconds() >= max(3, int(cfg["min_gap_sec"]))
                if gap_ok:
                    await db.ad_misses.insert_one({"ymid": ymid, "user_id": uid, "day": _day(), "purpose": "daily",
                                                   "code": code, "created_at": _now().isoformat()})
                    counted = True
        g = await _gate_with_pending(uid, cfg)
        g["counted"] = counted
        return g

    @r.post("/api/ads/client-error")
    async def client_error(body: Dict[str, Any] = None, current_user=Depends(get_current_user)):
        """Why an ad failed on the player's device — shown to the admin (Empty feed, Timeout, sdk, ...)."""
        msg = re.sub(r"[^\w .:/-]", "", str((body or {}).get("message") or "unknown"))[:80] or "unknown"
        await db.ad_errors.insert_one({"user_id": current_user.id, "day": _day(), "message": msg,
                                       "created_at": _now().isoformat()})
        return {"ok": True}

    async def handle_postback(q, ip: str) -> Dict[str, Any]:
        """Monetag's postback (also used by the admin's «Проверка рекламы»): every request is logged together with
        the server's answer, so the admin sees exactly what was decided for each event."""
        cfg = await get_config(db)
        if q.get("secret") != cfg["postback_secret"]:
            raise HTTPException(status_code=403, detail="bad secret")
        ymid = (q.get("ymid") or "").strip()
        event = (q.get("event") or q.get("event_type") or "impression").lower()
        reward = (q.get("reward") or q.get("reward_event_type") or "").lower()
        reward = reward if reward in ("valued", "non_valued") else ""
        log_id = str(uuid.uuid4())
        # every postback is logged (the admin sees what Monetag sends), answered with 200 so Monetag does not retry
        await db.ad_postbacks.insert_one({"id": log_id, "ymid": ymid[:140], "event": event[:20], "reward": reward, "day": _day(),
                                          "ip": ip, "test": bool(q.get("test")), "created_at": _now().isoformat()})
        res = await _postback_decide(ymid, event, reward, cfg)
        await db.ad_postbacks.update_one({"id": log_id}, {"$set": {"result": res}})
        return res

    async def _postback_decide(ymid: str, event: str, reward: str, cfg) -> Dict[str, Any]:
        if not ymid or not _ymid_ok(ymid):
            return {"ok": False, "reason": "no_ymid"}
        sess = await db.ad_sessions.find_one({"ymid": ymid}, {"_id": 0, "user_id": 1, "day": 1, "purpose": 1, "ref": 1})
        uid = (sess or {}).get("user_id") or _uid_from_ymid(ymid)
        if not uid or not await db.users.find_one({"id": uid}, {"_id": 0, "id": 1}):
            return {"ok": False, "reason": "unknown_user"}
        if event in ("click",):                      # the same show: a click is not one more view
            await db.ad_views.update_one({"ymid": ymid, "source": "postback"}, {"$set": {"clicked": True}})
            return {"ok": True, "counted": False, "reason": "click_same_show"}
        if event not in ("impression", "valued", "complete", "reward"):
            return {"ok": False, "reason": "event"}
        if await db.ad_views.find_one({"ymid": ymid, "source": "postback"}, {"_id": 0, "id": 1}):
            if reward:
                await db.ad_views.update_one({"ymid": ymid, "source": "postback"}, {"$set": {"reward": reward}})
            return {"ok": True, "counted": False, "reason": "already_counted"}   # a retry of a postback already counted
        await db.ad_views.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "day": (sess or {}).get("day") or _day(),
                                      "purpose": (sess or {}).get("purpose") or "daily", "source": "postback", "event": event,
                                      "ymid": ymid, "reward": reward, "created_at": _now().isoformat(),
                                      **({"ref": sess["ref"]} if (sess or {}).get("ref") else {})})
        out = {"ok": True, "counted": True, "purpose": (sess or {}).get("purpose") or "daily"}
        if out["purpose"] == "offer":                  # «Посмотри рекламу» on the Tasks page (offers.py)
            import offers as _offers
            await _offers.on_confirmed_view(db, uid, ymid, reward)
        if cfg.get("require_valued") and reward == "non_valued":
            out["note"] = "non_valued: with «только оплачиваемые» on, this view does not count for the bonus"
        return out

    @r.get("/api/ads/monetag/postback")
    async def postback(request: Request):
        """Monetag postback URL (set in the Monetag dashboard):
        https://<domain>/api/ads/monetag/postback?ymid={ymid}&event={event_type}&reward={reward_event_type}&secret=<postback_secret>"""
        q = dict(request.query_params)
        q.pop("test", None)
        return await handle_postback(q, request.client.host if request.client else "")

    async def adsgram_reward(telegram_id: str, ip: str, test_uid: str = "", only_ymid: str = "") -> Dict[str, Any]:
        """AdsGram's «Reward URL» (GET, [userId] = the player's Telegram id) — the server-side confirmation of a
        watched rewarded ad. AdsGram sends no ymid, so the player's latest ad show (started within 10 minutes, not
        confirmed yet) is the one confirmed. Logged like Monetag's postbacks, with the server's answer."""
        log_id = str(uuid.uuid4())
        await db.ad_postbacks.insert_one({"id": log_id, "network": "adsgram", "ymid": "", "event": "adsgram_reward",
                                          "telegram_id": str(telegram_id)[:32], "day": _day(), "ip": ip, "test": bool(test_uid),
                                          "created_at": _now().isoformat()})
        res: Dict[str, Any]
        uid = test_uid
        if not uid:
            tid = str(telegram_id or "").strip()
            q = [{"telegram_id": tid}]
            if tid.isdigit():
                q.append({"telegram_id": int(tid)})
            u = await db.users.find_one({"$or": q}, {"_id": 0, "id": 1}) if tid else None
            uid = (u or {}).get("id") or ""
        if not uid:
            res = {"ok": False, "reason": "unknown_user"}
        else:
            since = (_now() - timedelta(minutes=10)).isoformat()
            sq: Dict[str, Any] = {"user_id": uid, "created_at": {"$gte": since}}
            if only_ymid:
                sq["ymid"] = only_ymid
            sessions = await db.ad_sessions.find(sq, {"_id": 0}) \
                .sort("created_at", -1).limit(10).to_list(10)
            sess = None
            for x in sessions:
                if not await db.ad_views.find_one({"ymid": x["ymid"], "source": "postback"}, {"_id": 0, "id": 1}):
                    sess = x
                    break
            if not sess:
                res = {"ok": False, "reason": "no_open_show"}
            else:
                await db.ad_views.insert_one({"id": str(uuid.uuid4()), "user_id": uid, "day": sess.get("day") or _day(),
                                              "purpose": sess.get("purpose") or "daily", "source": "postback", "event": "impression",
                                              "network": "adsgram", "ymid": sess["ymid"], "reward": "valued",
                                              "created_at": _now().isoformat(), **({"ref": sess["ref"]} if sess.get("ref") else {})})
                res = {"ok": True, "counted": True, "purpose": sess.get("purpose") or "daily", "ymid": sess["ymid"]}
                if sess.get("purpose") == "offer":
                    import offers as _offers
                    await _offers.on_confirmed_view(db, uid, sess["ymid"], "valued")
        await db.ad_postbacks.update_one({"id": log_id}, {"$set": {"result": res, "ymid": res.get("ymid", "")}})
        return res

    @r.get("/api/ads/adsgram/reward")
    async def adsgram_reward_url(request: Request):
        """AdsGram «Reward URL»: https://<domain>/api/ads/adsgram/reward?userid=[userId]&secret=<postback_secret>"""
        cfg = await get_config(db)
        q = request.query_params
        if q.get("secret") != cfg["postback_secret"]:
            raise HTTPException(status_code=403, detail="bad secret")
        return await adsgram_reward(q.get("userid") or q.get("userId") or q.get("user_id") or "",
                                    request.client.host if request.client else "")

    @r.post("/api/admin/ads/test/adsgram-reward")
    async def test_adsgram_reward(body: Dict[str, Any] = None, admin=Depends(get_current_admin)):
        """Simulates AdsGram's reward request for the admin's test show — the answer is what the real endpoint returns."""
        body = body or {}
        ymid = str(body.get("ymid") or "")
        if not await db.ad_sessions.find_one({"ymid": ymid, "purpose": "admin_test", "user_id": admin.id}, {"_id": 0, "ymid": 1}):
            raise HTTPException(status_code=400, detail="Сначала нажмите «Новый тест»")
        return {"request": {"userid": "<Telegram id администратора>", "test": True},
                "response": await adsgram_reward("", "admin-test", test_uid=admin.id, only_ymid=ymid)}

    # ───────── admin «Проверка рекламы»: a test show with every step and the server's answers ─────────
    @r.post("/api/admin/ads/test/start")
    async def test_start(request: Request, admin=Depends(get_current_admin)):
        ymid = f"{admin.id}.t{secrets.token_hex(5)}"
        await db.ad_sessions.insert_one({"ymid": ymid, "user_id": admin.id, "day": _day(), "purpose": "admin_test",
                                         "created_at": _now().isoformat()})
        cfg = await get_config(db)
        zone = str(cfg["monetag_zone_id"] or "")
        h = request.headers
        country = h.get("cf-ipcountry") or h.get("x-country-code") or h.get("x-geo-country") or ""
        return {"ymid": ymid, "request_var": "admin_test", "country": country.upper()[:4],
                "adsgram": {"enabled": adsgram_on(cfg), "block_id": str(cfg.get("adsgram_block_id") or "")},
                "order": cfg.get("ads_order") or "monetag_first",
                "sdk": {"enabled": ads_active(cfg), "zone_id": zone, "sdk_src": cfg.get("sdk_src") or DEFAULT_SDK_SRC,
                        "sdk_fn": cfg.get("sdk_fn") or (f"show_{zone}" if zone else "")},
                # the other networks — the admin can test each of them even before switching it on for the players
                "networks": active_networks(cfg),
                "richads": {"pub_id": str(cfg.get("richads_pub_id") or ""), "app_id": str(cfg.get("richads_app_id") or "")},
                "gigapub": {"project_id": str(cfg.get("gigapub_project_id") or "")},
                "tads": {"widget_id": str(cfg.get("tads_widget_id") or "")},
                "custom": {"name": str(cfg.get("custom_name") or "Сеть"), "sdk_src": str(cfg.get("custom_sdk_src") or ""),
                           "show_fn": str(cfg.get("custom_show_fn") or ""), "args": str(cfg.get("custom_args") or "")},
                "load_timeout_ms": int(cfg.get("load_timeout_ms") or 3000)}

    @r.post("/api/admin/ads/test/report")
    async def test_report(body: Dict[str, Any] = None, admin=Depends(get_current_admin)):
        """What the server does with the app's report «реклама досмотрена» for a player (nothing is counted here)."""
        body = body or {}
        cfg = await get_config(db)
        ymid = str(body.get("ymid") or "")
        rt = str((body.get("sdk_result") or {}).get("reward_event_type") or "").lower()
        await db.ad_test_log.insert_one({"ymid": ymid[:140], "admin_id": admin.id, "kind": "client_report",
                                         "sdk_result": body.get("sdk_result"), "error": str(body.get("error") or "")[:200],
                                         "created_at": _now().isoformat()})
        if body.get("error"):
            return {"ok": False, "would_count": False,
                    "explain": f"Показ не состоялся ({body.get('error')}): игроку засчитано не будет. Приложение отправит ошибку в «Ошибки показа»."}
        if cfg.get("verify_postback"):
            explain = ("Включено «Засчитывать только подтверждённые»: отчёт приложения только отмечает показ как «ждёт подтверждения». "
                       "Засчитан он будет, когда придёт postback Monetag с этим ymid (смотрите ниже).")
            would = False
        else:
            explain = "Проверка через postback выключена: игроку показ засчитался бы сразу по отчёту приложения (с учётом минимальной паузы между рекламами)."
            would = True
        if cfg.get("require_valued") and rt == "non_valued":
            explain += " Monetag пометил показ как non_valued (неоплачиваемый) — при «только оплачиваемые» он не засчитается."
            would = False
        return {"ok": True, "would_count": would, "reward_event_type": rt or None, "verify_postback": bool(cfg.get("verify_postback")),
                "require_valued": bool(cfg.get("require_valued")), "explain": explain}

    @r.post("/api/admin/ads/test/postback")
    async def test_postback(body: Dict[str, Any] = None, admin=Depends(get_current_admin)):
        """Simulates Monetag's postback for the test ymid — the answer is EXACTLY what the real endpoint returns."""
        body = body or {}
        cfg = await get_config(db)
        ymid = str(body.get("ymid") or "")
        sess = await db.ad_sessions.find_one({"ymid": ymid, "purpose": "admin_test"}, {"_id": 0, "ymid": 1})
        if not sess:
            raise HTTPException(status_code=400, detail="Сначала нажмите «Новый тест»")
        q = {"ymid": ymid, "event": str(body.get("event") or "impression"), "reward": str(body.get("reward") or ""),
             "secret": cfg["postback_secret"], "test": True}
        return {"request": {k: v for k, v in q.items() if k != "secret"}, "response": await handle_postback(q, "admin-test")}

    @r.get("/api/admin/ads/test/{ymid}")
    async def test_status(ymid: str, admin=Depends(get_current_admin)):
        """Everything the server knows about the test show: postbacks that came (real or simulated) and its answers."""
        pbs = await db.ad_postbacks.find({"ymid": ymid}, {"_id": 0, "ip": 0}).sort("created_at", 1).to_list(50)
        views = await db.ad_views.find({"ymid": ymid}, {"_id": 0}).sort("created_at", 1).to_list(20)
        return {"ymid": ymid, "postbacks": pbs, "views": views}

    @r.get("/api/admin/ads")
    async def a_get(_=Depends(get_current_admin)):
        cfg = await get_config(db)
        today = _day()
        errs: Dict[str, int] = {}
        for e in await db.ad_errors.find({"day": today}, {"_id": 0, "message": 1}).to_list(5000):
            errs[e.get("message") or "unknown"] = errs.get(e.get("message") or "unknown", 0) + 1
        last_pb = await db.ad_postbacks.find({}, {"_id": 0}).sort("created_at", -1).limit(1).to_list(1)
        return {**cfg,
                "views_today": await db.ad_views.count_documents({"day": today, "source": "client"}),
                "postbacks_today": await db.ad_views.count_documents({"day": today, "source": "postback"}),
                "postbacks_raw_today": await db.ad_postbacks.count_documents({"day": today}),
                "players_today": len(await db.ad_views.distinct("user_id", {"day": today})),
                "no_ad_players_today": len(await db.ad_misses.distinct("user_id", {"day": today})),
                "errors_today": errs, "last_postback": last_pb[0] if last_pb else None,
                "adsgram_paused_until": await adsgram_paused_until(db),
                "adsgram_paused_reason": ((await db.admin_settings.find_one({"type": "ads_runtime"}, {"_id": 0}) or {})
                                          .get("adsgram_paused_reason") or "")}

    @r.post("/api/admin/ads/adsgram-resume")
    async def a_adsgram_resume(_=Depends(get_current_admin)):
        """The admin: «блок AdsGram уже активен» — players get AdsGram again right away."""
        await db.admin_settings.update_one({"type": "ads_runtime"}, {"$set": {"type": "ads_runtime", "adsgram_paused_until": ""}},
                                           upsert=True)
        return {"ok": True}

    @r.put("/api/admin/ads")
    async def a_put(body: Dict[str, Any], _=Depends(get_current_admin)):
        upd = {k: v for k, v in body.items() if k in DEFAULTS and k not in ("sdk_src", "sdk_fn", "postback_secret")}
        if "sdk_tag" in upd:
            tag = str(upd["sdk_tag"] or "").strip()
            if tag:
                try:
                    upd.update(parse_sdk_tag(tag))
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e))
                upd["sdk_tag"] = tag[:2000]
            else:
                upd.update({"sdk_tag": "", "sdk_src": "", "sdk_fn": ""})
        if "daily_ads_required" in upd:
            upd["daily_ads_required"] = max(0, min(5, int(upd["daily_ads_required"] or 0)))
        if "no_ad_attempts" in upd:
            upd["no_ad_attempts"] = max(1, min(5, int(upd["no_ad_attempts"] or 2)))
        if "min_gap_sec" in upd:
            upd["min_gap_sec"] = max(0, min(120, int(upd["min_gap_sec"] or 0)))
        if "monetag_zone_id" in upd:
            upd["monetag_zone_id"] = "".join(ch for ch in str(upd["monetag_zone_id"]) if ch.isdigit())
        if "adsgram_block_id" in upd:
            upd["adsgram_block_id"] = "".join(ch for ch in str(upd["adsgram_block_id"] or "") if ch.isalnum() or ch == "-")[:40]
        if "ads_order" in upd and upd["ads_order"] not in ADS_ORDERS:
            upd["ads_order"] = "monetag_first"
        if "network_order" in upd:
            seen = []
            for n in (upd["network_order"] or []):
                n = clean_network(n)
                if n and n not in seen:
                    seen.append(n)
            upd["network_order"] = seen
        for k in ("richads_pub_id", "richads_app_id", "gigapub_project_id", "tads_widget_id"):
            if k in upd:
                upd[k] = re.sub(r"[^A-Za-z0-9_-]", "", str(upd[k] or ""))[:40]
        if "custom_name" in upd:
            upd["custom_name"] = re.sub(r"[<>\"'`]", "", str(upd["custom_name"] or ""))[:30] or "Сеть"
        if "custom_sdk_src" in upd:
            src = str(upd["custom_sdk_src"] or "").strip()
            if src and not re.match(r"^https://[A-Za-z0-9.-]+(/[^\s\"'<>]*)?$", src):
                raise HTTPException(status_code=400, detail="Адрес скрипта сети: только https://…")
            upd["custom_sdk_src"] = src[:300]
        if "custom_show_fn" in upd:
            fn = str(upd["custom_show_fn"] or "").strip()
            if fn and not re.match(r"^[A-Za-z_$][A-Za-z0-9_$]{0,63}(\.[A-Za-z_$][A-Za-z0-9_$]{0,63}){0,2}$", fn):
                raise HTTPException(status_code=400, detail="Функция показа: имя вроде show_123 или window.sdk.show")
            upd["custom_show_fn"] = fn
        if "custom_args" in upd:
            a = str(upd["custom_args"] or "").strip()
            if a:
                import json as _json
                try:
                    _json.loads(a)
                except ValueError:
                    raise HTTPException(status_code=400, detail="Параметры вызова — JSON, например {\"spotId\": 123}")
            upd["custom_args"] = a[:500]
        for k, lo, hi in (("load_timeout_ms", 1000, 15000), ("cooldown_fails", 1, 10), ("cooldown_min", 0, 60),
                          ("warm_delay_ms", 0, 10000)):
            if k in upd:
                try:
                    upd[k] = max(lo, min(hi, int(float(upd[k]))))
                except (TypeError, ValueError):
                    upd.pop(k)
        for k in ("enabled", "verify_postback", "require_valued", "adsgram_enabled", "no_ad_skip",
                  "richads_enabled", "gigapub_enabled", "tads_enabled", "custom_enabled", "auto_order"):
            if k in upd:
                upd[k] = bool(upd[k])
        await db.admin_settings.update_one({"type": "ads"}, {"$set": {"type": "ads", **upd}}, upsert=True)
        return await a_get()

    return r
