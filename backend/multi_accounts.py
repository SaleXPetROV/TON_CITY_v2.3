"""Мульти-аккаунты — one picture from every signal (owner, 6 Dec 2026: «один раздел, в котором вся информация»).

The signals (each kept by its own module, which also feeds the game's own limits):
  device  — the same app storage id (device_watch, kind "id"): accounts switched in one Telegram / browser   weight 4
  wallet  — withdrawals to the same TON wallet (transactions)                                                weight 4
  fp      — the same device fingerprint (device_watch, kind "fp"): identical phone models may share it      weight 2
  visitor — the same FingerprintJS visitor at sign-up / sign-in (antifraud.fingerprints)                      weight 2
  ip      — the same IP (ip_watch); counts up to twice (two shared IPs say more than one)                     weight 1
A mark shared by more than BIG_GROUP accounts (a mobile operator's IP, a popular phone) links nobody.
Two accounts are LINKED when their marks add up to LINK (3): one device, one wallet, a fingerprint + an IP, …
Linked accounts form a group (connected components); its risk is the strongest link inside:
  high   — ≥ HIGH (5): one device / wallet plus anything else; medium — the rest.
A «high» group needs a device or a wallet in its strongest link (two fingerprints + an IP stay «medium»).
A group that also has «the invited friend» inside (referrerId) is marked: bonuses for friends were farmed.

The admin decides on a whole group (db.multi_account_reviews, key = the accounts of the group): «не мульти» (a
family, an office) hides it and every part of it — until another account joins, which makes a new key — or
«мульти» (confirmed).
Automatic payouts (withdrawals.approve auto=True: the standard 24 h payout, the investors' priority one, the
instant bank payout) wait for the admin while the account is in a high-risk group nobody looked at: the request
stays pending with `auto_hold`, the admin pays or rejects it by hand, or marks the group «не мульти» / hides the
mark that linked it (every automatic run checks the held requests again and pays the ones no longer held). Setting: game_settings {type: "multi_accounts"}.hold_auto_payouts (default on).

    GET  /api/admin/multi                 groups + totals + held payouts + settings + Turnstile counters
    GET  /api/admin/multi/export.csv      the groups as a file
    POST /api/admin/multi/review          {key, user_ids, decision: not_multi | multi | clear, note}
    PUT  /api/admin/multi/settings        {hold_auto_payouts}
(blocking, the daily Telegram report, «не мульти» for one IP / device, the old events' clean-up: the existing
/api/admin/multi-ip/*, /multi-device/*, /multi-accounts/cleanup endpoints.)
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import itertools
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from fastapi import APIRouter, Body, Depends, HTTPException

from core import ttl_cache
from core.dtutils import to_aware

logger = logging.getLogger(__name__)

WEIGHT = {"device": 4, "wallet": 4, "fp": 2, "visitor": 2, "ip": 1}
CAP = {"ip": 2}                           # how many shared marks of a kind count (others: 1)
SIGNAL_RU = {"device": "одно устройство", "wallet": "один кошелёк вывода", "fp": "одинаковый отпечаток",
             "visitor": "один отпечаток при входе", "ip": "общий IP"}
LINK, HIGH, BIG_GROUP = 3, 5, 25
SETTINGS_TYPE = "multi_accounts"
CACHE_S = 300
_CACHE = "multi_accounts:"                 # core.ttl_cache key prefix, + "<days>:"


def _iso(v) -> Optional[str]:
    d = to_aware(v)
    return d.isoformat() if d else (str(v) if v else None)


def group_key(user_ids: Iterable[str]) -> str:
    """The id of a group = its accounts: one more account → a new group, the old decision does not cover it."""
    return hashlib.sha256("|".join(sorted(user_ids)).encode()).hexdigest()[:16]


async def get_settings(db) -> Dict[str, Any]:
    doc = await db.game_settings.find_one({"type": SETTINGS_TYPE}, {"_id": 0}) or {}
    return {"hold_auto_payouts": doc.get("hold_auto_payouts", True) is not False}


# ─────────────────────────────── the marks ───────────────────────────────
async def _marks(db, days: int) -> List[Dict[str, Any]]:
    """[{signal, key, label, users: set}] — every mark shared by 2+ accounts (marks the admin hid are left out)."""
    import device_watch
    import ip_watch
    out: List[Dict[str, Any]] = []
    for g in (await device_watch.groups(db, days=days, min_users=2))["groups"]:
        sig = "device" if g.get("kind") == "id" else "fp"
        out.append({"signal": sig, "key": g["dev"], "label": ", ".join(g.get("labels") or []) or g["ip"],
                    "users": {u["id"] for u in g["users"]}})
    for g in (await ip_watch.groups(db, days=days, min_users=2))["groups"]:
        out.append({"signal": "ip", "key": g["ip_bidx"], "label": g["ip"], "users": {u["id"] for u in g["users"]}})
    since = datetime.now(timezone.utc) - timedelta(days=days)
    vis: Dict[str, Set[str]] = {}
    async for r in db.fingerprints.find({"visitor_id": {"$nin": [None, ""]}, "user_id": {"$nin": [None, ""]},
                                         "created_at": {"$gte": since}}, {"_id": 0, "visitor_id": 1, "user_id": 1}):
        vis.setdefault(str(r["visitor_id"]), set()).add(str(r["user_id"]))
    out += [{"signal": "visitor", "key": k, "label": k[:12], "users": u} for k, u in vis.items() if len(u) >= 2]
    from core.helpers import to_raw
    wal: Dict[str, Set[str]] = {}
    async for t in db.transactions.find({"tx_type": {"$in": ["withdrawal", "instant_withdrawal"]},
                                         "user_id": {"$nin": [None, ""]}, "created_at": {"$gte": since.isoformat()}},
                                        {"_id": 0, "user_id": 1, "user_wallet": 1, "user_raw_address": 1, "to_address": 1}):
        a = t.get("user_wallet") or t.get("user_raw_address") or t.get("to_address")
        if a and a != "Система":
            wal.setdefault(str(to_raw(a)).lower(), set()).add(str(t["user_id"]))
    out += [{"signal": "wallet", "key": k, "label": k[:10] + "…" + k[-6:], "users": u} for k, u in wal.items() if len(u) >= 2]
    return out


def _too_common(m: Dict[str, Any]) -> bool:
    """A mark shared by too many accounts links nobody by itself: a mobile operator's IP, a popular phone model,
    an exchange's deposit wallet. Never the app-storage id: it is random per install, so a hundred accounts on
    one id is a farm (and a player could otherwise switch a link off by putting the id on throwaway accounts)."""
    return m["signal"] != "device" and len(m["users"]) > BIG_GROUP


def _pair_scores(marks: List[Dict[str, Any]]) -> Dict[Tuple[str, str], Dict[str, int]]:
    pairs: Dict[Tuple[str, str], Dict[str, int]] = {}
    crowded: List[Dict[str, Any]] = []
    for m in marks:
        if len(m["users"]) < 2:
            continue
        if _too_common(m):
            crowded.append(m)
            continue
        users = sorted(m["users"])
        # a device on very many accounts: a star from its first account links them all (n - 1 pairs, not n²/2)
        it = itertools.combinations(users, 2) if len(users) <= BIG_GROUP else ((users[0], u) for u in users[1:])
        for a, b in it:
            c = pairs.setdefault((a, b), {})
            c[m["signal"]] = c.get(m["signal"], 0) + 1
    # … but a too-common mark still counts between accounts already linked by a device or a wallet: crowding
    # the IP with throwaway accounts must not lower a farm's risk and release its held payout
    of: Dict[str, Set[int]] = {}
    for i, m in enumerate(crowded):
        for u in m["users"]:
            of.setdefault(u, set()).add(i)
    if of:
        for (a, b), c in pairs.items():
            if "device" in c or "wallet" in c:
                for i in of.get(a, set()) & of.get(b, set()):
                    c[crowded[i]["signal"]] = c.get(crowded[i]["signal"], 0) + 1
    return pairs


def score(counts: Dict[str, int]) -> int:
    return sum(WEIGHT[s] * min(n, CAP.get(s, 1)) for s, n in counts.items())


def _components(edges: Iterable[Tuple[str, str]]) -> List[Set[str]]:
    parent: Dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    comps: Dict[str, Set[str]] = {}
    for x in list(parent):
        comps.setdefault(find(x), set()).add(x)
    return list(comps.values())


# ─────────────────────────────── the groups ───────────────────────────────
async def build(db, days: int = 30) -> Dict[str, Any]:
    """Every group of linked accounts (all of them; filtering is the view's job). Cached CACHE_S per period."""
    return await ttl_cache.cached(f"{_CACHE}{days}:", CACHE_S, lambda: _build(db, days), owner=db)


async def _build(db, days: int) -> Dict[str, Any]:
    marks = await _marks(db, days)
    linked = {p: c for p, c in _pair_scores(marks).items() if score(c) >= LINK}
    comps = _components(linked)
    group_of = {u: i for i, comp in enumerate(comps) for u in comp}
    links_of: List[List[Dict[str, int]]] = [[] for _ in comps]
    for (a, _b), c in linked.items():
        links_of[group_of[a]].append(c)
    marks_of: List[List[Dict[str, Any]]] = [[] for _ in comps]
    for m in marks:
        hits: Dict[int, int] = {}
        for u in m["users"]:
            if u in group_of:
                hits[group_of[u]] = hits.get(group_of[u], 0) + 1
        for i, n in hits.items():
            if n >= 2:
                marks_of[i].append(m)
    uids = {u for c in comps for u in c}
    docs = {u["id"]: u async for u in db.users.find(
        {"id": {"$in": list(uids)}},
        {"_id": 0, "id": 1, "username": 1, "display_name": 1, "telegram_username": 1, "is_blocked": 1,
         "block_reason": 1, "is_admin": 1, "created_at": 1, "balance_ton": 1, "bonus_balance": 1, "referrerId": 1,
         "last_activity_at": 1, "last_login": 1})} if uids else {}
    paid: Dict[str, float] = {}
    if uids:
        async for r in db.transactions.aggregate([
                {"$match": {"user_id": {"$in": list(uids)}, "status": "completed",
                            "tx_type": {"$in": ["withdrawal", "instant_withdrawal"]}}},
                {"$group": {"_id": "$user_id", "s": {"$sum": "$net_amount"}}}]):
            paid[r["_id"]] = float(r.get("s") or 0)
    reviews = {r["key"]: r async for r in db.multi_account_reviews.find({}, {"_id": 0})}
    groups = []
    for comp, links, own in zip(comps, links_of, marks_of):
        key = group_key(comp)
        best = max(score(c) for c in links)
        high = any(score(c) >= HIGH and ("device" in c or "wallet" in c) for c in links)
        signals = sorted({s for c in links for s in c}, key=lambda s: -WEIGHT[s])
        evidence = [{"signal": m["signal"], "signal_ru": SIGNAL_RU[m["signal"]], "key": m["key"], "label": m["label"],
                     "users": sorted(m["users"] & comp), "accounts_total": len(m["users"])} for m in own]
        evidence.sort(key=lambda e: (-WEIGHT[e["signal"]], -len(e["users"])))
        accounts = []
        for u in sorted(comp, key=lambda x: _iso((docs.get(x) or {}).get("created_at")) or "9999"):
            d = docs.get(u) or {}
            accounts.append({
                "id": u, "username": d.get("username") or d.get("display_name") or "—",
                "telegram_username": d.get("telegram_username"), "admin": bool(d.get("is_admin")),
                "blocked": bool(d.get("is_blocked")), "block_reason": d.get("block_reason"),
                "created_at": _iso(d.get("created_at")), "last_active": _iso(d.get("last_activity_at") or d.get("last_login")),
                "balance_city": round((float(d.get("balance_ton") or 0) + float(d.get("bonus_balance") or 0)) * 1000, 2),
                "withdrawn_ton": round(paid.get(u, 0.0), 4),
                "invited_by": d.get("referrerId") if d.get("referrerId") in comp else None})
        rv = reviews.get(key) or next((r for r in reviews.values() if r.get("decision") == "not_multi"
                                       and comp <= set(r.get("user_ids") or [])), {})
        groups.append({
            "key": key, "level": "high" if high else "medium", "score": best, "signals": signals,
            "signals_ru": [SIGNAL_RU[s] for s in signals], "accounts": accounts, "count": len(accounts),
            "blocked": sum(1 for a in accounts if a["blocked"]),
            "withdrawn_ton": round(sum(a["withdrawn_ton"] for a in accounts), 4),
            "self_referrals": sum(1 for a in accounts if a["invited_by"]),
            "evidence": evidence[:30], "review": rv.get("decision") or "", "review_note": rv.get("note") or "",
            "reviewed_by": rv.get("by"), "reviewed_at": rv.get("at")})
    groups.sort(key=lambda g: (g["review"] == "not_multi", g["level"] != "high", -g["score"], -g["count"]))
    return {"days": days, "groups": groups, "by_user": {a["id"]: g for g in groups for a in g["accounts"]}}


def live_groups(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the admin has to look at: every group but the ones marked «не мульти»."""
    return [g for g in data["groups"] if g["review"] != "not_multi"]


def totals(groups: List[Dict[str, Any]]) -> Dict[str, int]:
    """The numbers over the list of the admin page — the daily Telegram report shows the same ones."""
    return {"groups": len(groups), "high": sum(1 for g in groups if g["level"] == "high"),
            "accounts": len({a["id"] for g in groups for a in g["accounts"]}),
            "blocked": len({a["id"] for g in groups for a in g["accounts"] if a["blocked"]}),
            "self_referrals": sum(g["self_referrals"] for g in groups)}


def invalidate(days: Optional[int] = None) -> None:
    ttl_cache.invalidate(_CACHE if days is None else f"{_CACHE}{days}:")


async def hold_for(db, uid: str) -> Optional[Dict[str, Any]]:
    """The reason an automatic payout of this account waits for the admin, or None."""
    if not uid or not (await get_settings(db))["hold_auto_payouts"]:
        return None
    g = (await build(db))["by_user"].get(uid)
    if not g or g["level"] != "high" or g["review"] == "not_multi":
        return None
    return {"reason": "multi_account", "group": g["key"], "accounts": g["count"], "signals": g["signals_ru"],
            "at": datetime.now(timezone.utc).isoformat()}


async def lift_holds(db, flt: Dict[str, Any]) -> int:
    """Release held automatic payouts (the next run pays them) and drop the note from the admins' Telegram cards."""
    import withdrawals
    held = await db.transactions.find({**flt, "status": "pending", "auto_hold": {"$exists": True}}, {"_id": 0}).to_list(500)
    if held:
        await db.transactions.update_many({"id": {"$in": [t["id"] for t in held]}, "status": "pending"},
                                          {"$unset": {"auto_hold": ""}})
    for tx in held:
        await withdrawals.update_admin_card(db, tx)
    return len(held)


def csv_report(data: Dict[str, Any], tz: str = "UTC") -> bytes:
    from zoneinfo import ZoneInfo
    try:
        zone = ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001
        tz, zone = "UTC", timezone.utc

    def when(v) -> str:
        d = to_aware(v)
        return d.astimezone(zone).strftime("%Y-%m-%d %H:%M") if d else ""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Группа", "Риск", "Признаки", "Решение", "ID игрока", "Ник", f"Создан ({tz})", "Заблокирован",
                "Баланс $CITY", "Выведено GRAM", "Приглашён аккаунтом группы"])
    for i, g in enumerate(data["groups"], 1):
        for a in g["accounts"]:
            w.writerow([i, "высокий" if g["level"] == "high" else "средний", ", ".join(g["signals_ru"]),
                        {"not_multi": "не мульти", "multi": "мульти"}.get(g["review"], ""), a["id"], a["username"],
                        when(a["created_at"]), "да" if a["blocked"] else "", a["balance_city"], a["withdrawn_ton"],
                        "да" if a["invited_by"] else ""])
    return ("﻿" + buf.getvalue()).encode("utf-8")


# ─────────────────────────────── admin ───────────────────────────────
def _who(admin) -> str:
    return getattr(admin, "email", None) or getattr(admin, "username", None) or "admin"


async def _audit(db, admin, action: str, **extra) -> None:
    """What was decided (the middleware's own entry has only the path)."""
    try:
        await db.admin_audit_log.insert_one({"action": action, "admin": _who(admin),
                                             "at": datetime.now(timezone.utc).isoformat(), **extra})
    except Exception as e:  # noqa: BLE001
        logger.warning("multi_accounts audit: %s", e)


def create_multi_accounts_router(db, admin_dependency) -> APIRouter:
    router = APIRouter(prefix="/api/admin/multi", tags=["multi-accounts"])

    @router.get("")
    async def r_list(days: int = 30, level: str = "all", q: str = "", show_reviewed: bool = False, fresh: bool = False,
                     _=Depends(admin_dependency)):
        import antifraud
        import ip_watch
        days = max(1, min(int(days), 90))
        if fresh:
            invalidate(days)
        data = await build(db, days)
        ql = (q or "").strip().lower()
        groups = [g for g in data["groups"]
                  if (level == "all" or g["level"] == level)
                  and (show_reviewed or g["review"] != "not_multi")
                  and (not ql or any(ql in (a["username"] or "").lower() or ql in a["id"].lower()
                                     or ql in (a["telegram_username"] or "").lower() for a in g["accounts"])
                       or any(ql in (e["label"] or "").lower() for e in g["evidence"]))]
        (held, ign_ips, ign_devs, settings, report, passed, failed, events, failed_list) = await asyncio.gather(
            db.transactions.find({"status": "pending", "auto_hold": {"$exists": True}},
                                 {"_id": 0, "id": 1, "user_id": 1, "user_username": 1, "net_amount": 1,
                                  "created_at": 1, "auto_hold": 1}).sort("created_at", -1).to_list(100),
            db.user_ips_ignored.find({}, {"_id": 0}).to_list(1000),
            db.user_devices_ignored.find({}, {"_id": 0}).to_list(1000),
            get_settings(db), ip_watch.get_settings(db),
            db.fingerprints.count_documents({"turnstile.success": True}),
            db.fingerprints.count_documents({"turnstile.success": False}),
            db.fingerprints.estimated_document_count(),
            antifraud.failed_challenges(db))
        hidden = ([{"signal": "ip", "key": d["ip_bidx"], "note": d.get("note") or "", "by": d.get("by"), "at": d.get("at")}
                   for d in ign_ips]
                  + [{"signal": "device", "key": d["dev"], "note": d.get("note") or "", "by": d.get("by"), "at": d.get("at")}
                     for d in ign_devs])
        return {
            "hidden_marks": hidden,
            "days": days, "groups": groups[:300],
            "totals": {**totals(live_groups(data)),
                       "reviewed": sum(1 for g in data["groups"] if g["review"]), "held": len(held)},
            "held": held, "settings": settings, "report": report,
            "turnstile": {"enabled": antifraud.turnstile_enabled(), "passed": passed, "failed": failed,
                          "events": events, "failed_list": failed_list},
            "weights": {"link": LINK, "high": HIGH, "big_group": BIG_GROUP,
                        "signals": [{"key": k, "ru": SIGNAL_RU[k], "weight": w} for k, w in WEIGHT.items()]}}

    @router.get("/export.csv")
    async def r_export(days: int = 30, _=Depends(admin_dependency)):
        import ip_watch
        from fastapi.responses import Response
        data = await build(db, max(1, min(int(days), 90)))
        fname = f"multi_groups_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.csv"
        return Response(content=csv_report(data, (await ip_watch.get_settings(db))["tz"]),
                        media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    @router.post("/review")
    async def r_review(body: Dict[str, Any] = Body(...), admin=Depends(admin_dependency)):
        ids = sorted({str(x) for x in (body.get("user_ids") or []) if str(x).strip()})[:500]
        key = str(body.get("key") or "")
        decision = body.get("decision")
        if len(ids) < 2 or key != group_key(ids):
            raise HTTPException(status_code=400, detail="Группа изменилась — обновите список")
        if decision not in ("not_multi", "multi", "clear"):
            raise HTTPException(status_code=400, detail="Неизвестное решение")
        if decision == "clear":
            await db.multi_account_reviews.delete_one({"key": key})
        else:
            await db.multi_account_reviews.update_one({"key": key}, {"$set": {
                "key": key, "user_ids": ids, "decision": decision, "note": str(body.get("note") or "")[:300],
                "by": _who(admin), "at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        lifted = await lift_holds(db, {"user_id": {"$in": ids}}) if decision == "not_multi" else 0
        await _audit(db, admin, f"multi_review_{decision}", group=key, user_ids=ids, lifted=lifted)
        invalidate()
        return {"ok": True, "lifted": lifted}

    @router.put("/settings")
    async def r_settings(body: Dict[str, Any] = Body(...), admin=Depends(admin_dependency)):
        hold = bool(body.get("hold_auto_payouts", True))
        await db.game_settings.update_one({"type": SETTINGS_TYPE},
                                          {"$set": {"type": SETTINGS_TYPE, "hold_auto_payouts": hold}}, upsert=True)
        lifted = 0 if hold else await lift_holds(db, {})      # switched off: nothing waits any more
        await _audit(db, admin, f"multi_hold_{'on' if hold else 'off'}", lifted=lifted)
        return await get_settings(db)

    return router
