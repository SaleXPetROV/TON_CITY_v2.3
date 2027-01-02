"""Admin: players — statistics, search, blocking, balance adjustments, accounts that share an IP or a device."""
from typing import Dict, Optional, List
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from business_config import BUSINESSES, UPGRADE_COST_MULTIPLIER
from core import ttl_cache
from core.helpers import resolve_owner_keys, owner_businesses_query
from api.access import finance_admin, get_admin_user, require_scope
from api.admin_transactions import PENDING_WITHDRAWAL_Q
from api.base import db, logger
from api.catalog import BUSINESS_TYPES, USER_SECRET_PROJECTION
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


@admin_router.post("/adjustments/{player_id}")
async def admin_adjustment(player_id: str, body: dict, admin: User = Depends(finance_admin)):
    from core.adjustments import apply
    return await apply(db,admin.id,player_id,body)


@admin_router.get("/adjustments/{player_id}")
async def pending_adjustments(player_id: str, admin: User = Depends(require_scope("finance"))):
    return await db.admin_adjustments.find({"target":player_id,"status":"pending"}).sort("created_at",-1).limit(100).to_list(100)


@admin_router.post("/adjustments/{operation}/approve")
async def approve_adjustment(operation: str, admin: User = Depends(finance_admin)):
    from core.adjustments import approve
    return await approve(db,admin.id,operation)

@admin_router.get("/stats")
async def admin_get_stats(admin: User = Depends(get_admin_user)):
    """Get admin statistics"""
    stats = await db.admin_stats.find_one({"type": "treasury"}, {"_id": 0})
    
    # Count by status
    pending_withdrawals = await db.transactions.count_documents(PENDING_WITHDRAWAL_Q)
    total_users = await db.users.count_documents({})
    active_users = await db.users.count_documents({"last_login": {"$gte": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()}})
    
    # Revenue breakdown
    pipeline = [
        {"$match": {"status": "completed"}},
        {"$group": {
            "_id": "$tx_type",
            "total": {"$sum": "$amount_ton"},
            "count": {"$sum": 1}
        }}
    ]
    revenue_breakdown = await ttl_cache.ready(
        "admin:revenue", 30, lambda: db.transactions.aggregate(pipeline).to_list(20), owner=db)

    # ---- Online now: users active in the last 5 minutes (web + Telegram) ----
    # Accurate presence is tracked in db.online_presence via the frontend
    # heartbeat (source = 'web' | 'telegram'), plus: live WebSocket connections
    # (web) and Telegram BOT interactions (telegram_mappings.last_activity_at).
    # We keep SEPARATE web/telegram sets and a deduped TOTAL (a user online in
    # both counts once in the total).
    now = datetime.now(timezone.utc)
    online_threshold = now - timedelta(minutes=5)
    online_threshold_iso = online_threshold.isoformat()

    # Every online PERSON is counted once and in ONE place, so «Веб» + «Telegram» = «всего».
    # Before, a Mini App player was also counted as «Веб» (its WebSocket / the in-memory heartbeat went to the web set
    # unconditionally) and a wallet player twice (heartbeat stored both the wallet and the id): 42 = 41 + 36 − 35.
    #   source of a person: the app's heartbeat (web / telegram Mini App) → else a live socket (web)
    #                       → else only the Telegram BOT was used (telegram).
    source: Dict[str, str] = {}
    bot_only = 0

    # 1) app heartbeat (canonical user id + source)
    try:
        async for _p in db.online_presence.find(
            {"last_seen": {"$gte": online_threshold_iso}},
            {"_id": 0, "user_id": 1, "source": 1},
        ):
            _uidp = _p.get("user_id")
            if _uidp:
                source[str(_uidp)] = "telegram" if _p.get("source") == "telegram" else "web"
    except Exception as _e:
        logger.warning(f"online: presence query failed: {_e}")

    # 2) live sockets are marks of the same table (core/presence.py)

    # 3) the Telegram BOT used in the last 5 min by someone who is not in the app → telegram
    tg_chat_ids = set()
    try:
        async for _m in db.telegram_mappings.find(
            {"last_activity_at": {"$gte": online_threshold_iso}},
            {"_id": 0, "chat_id": 1},
        ):
            _cid = _m.get("chat_id")
            if _cid is not None:
                tg_chat_ids.add(str(_cid))
    except Exception as _e:
        logger.warning(f"online: telegram activity query failed: {_e}")
    if tg_chat_ids:
        linked = {}
        try:
            async for _u in db.users.find(
                {"telegram_chat_id": {"$in": list(tg_chat_ids)}},
                {"_id": 0, "id": 1, "telegram_chat_id": 1, "email": 1, "wallet_address": 1, "username": 1},
            ):
                linked[str(_u.get("telegram_chat_id"))] = _u
        except Exception as _e:
            logger.warning(f"online: telegram->user resolve failed: {_e}")
        for _cid in tg_chat_ids:
            _u = linked.get(_cid)
            _canon = (_u.get("id") or _u.get("email") or _u.get("wallet_address") or _u.get("username")) if _u else None
            key = str(_canon or f"tg:{_cid}")
            if key not in source:
                source[key] = "telegram"
                bot_only += 1

    online_web = sum(1 for v in source.values() if v == "web")
    online_telegram = sum(1 for v in source.values() if v == "telegram")
    online_now = len(source)

    # Активные/неактивные пользователи по активности на рынке
    # (куплено ≥40 ИЛИ продано ≥100 ед. товара за 10 дней).
    try:
        from inactivity import get_activity_stats
        _act = await ttl_cache.ready("admin:activity", 30, lambda: get_activity_stats(db), owner=db)
    except Exception as _e:
        logger.warning(f"activity stats failed: {_e}")
        _act = {}

    return {
        "treasury": stats or {},
        "pending_withdrawals": pending_withdrawals,
        "total_users": total_users,
        "active_users_7d": active_users,
        "online_now": online_now,
        "online_web": online_web,
        "online_telegram": online_telegram,
        "online_telegram_bot_only": bot_only,
        "market_active_users": _act.get("active", 0),
        "market_inactive_users": _act.get("inactive", 0),
        "market_activity": _act,
        "revenue_breakdown": {r["_id"]: {"total": r["total"], "count": r["count"]} for r in revenue_breakdown}
    }


@admin_router.get("/inactivity/stats")
async def admin_inactivity_stats(admin: User = Depends(get_admin_user)):
    """Активность пользователей на рынке (активные/неактивные)."""
    from inactivity import get_activity_stats
    return await ttl_cache.ready("admin:activity", 30, lambda: get_activity_stats(db), owner=db)


@admin_router.post("/inactivity/seize")
async def admin_inactivity_seize(admin: User = Depends(get_admin_user)):
    """Вручную запустить изъятие бизнесов у неактивных пользователей."""
    from inactivity import seize_inactive_businesses
    result = await seize_inactive_businesses(db)
    return {"ok": True, **result}


@admin_router.get("/users")
async def admin_get_users(skip: int = 0, limit: int = 50, q: str = "", admin: User = Depends(get_admin_user)):
    """Users for the admin, 50 at a time (newest first), with a server-side search
    over username / e-mail / wallet / id so the whole base is searchable."""
    import re as _re
    limit = max(1, min(50, int(limit))); skip = max(0, int(skip))
    flt: dict = {}
    q = (q or "").strip()
    if q:
        rx = {"$regex": _re.escape(q[:64]), "$options": "i"}
        flt = {"$or": [{"id": q}, {"username": rx}, {"email": rx}, {"wallet_address": rx}, {"display_name": rx}]}
    cur = db.users.find(flt, USER_SECRET_PROJECTION).sort([("created_at", -1), ("id", 1)]).skip(skip).limit(limit)
    users = await cur.to_list(limit)
    total = await db.users.count_documents(flt)
    return {"users": users, "total": total, "skip": skip, "limit": limit, "has_more": skip + len(users) < total}

@admin_router.get("/user/{user_id}")
async def admin_get_user_detail(user_id: str, admin: User = Depends(get_admin_user)):
    """Get detailed user info for admin"""
    user = await db.users.find_one({"id": user_id}, USER_SECRET_PROJECTION)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Get businesses
    _owner_keys_admin = await resolve_owner_keys(db, user_id)
    businesses = await db.businesses.find(owner_businesses_query(_owner_keys_admin), {"_id": 0}).to_list(100)
    
    # Get credits
    credits = await db.credit_loans.find({"borrower_id": user_id}, {"_id": 0}).to_list(100)
    
    # Calculate debt
    active_debt = sum(c.get("remaining_amount", 0) for c in credits if c.get("status") in ["active", "overdue"])
    
    # Business value
    total_business_value = sum(
        BUSINESS_TYPES.get(b.get("business_type"), {}).get("base_price", 0) * (1 + 0.5 * (b.get("level", 1) - 1))
        for b in businesses
    )
    
    return {
        **user,
        "businesses": [{"id": b["id"], "type": b["business_type"], "level": b.get("level", 1)} for b in businesses],
        "businesses_count": len(businesses),
        "credits": credits,
        "active_debt": active_debt,
        "total_business_value": total_business_value,
        "available_withdrawal": max(0, user.get("balance_ton", 0) - active_debt)
    }

@admin_router.post("/user/{user_id}/unblock-withdrawal")
async def admin_unblock_user_withdrawal(user_id: str, admin: User = Depends(get_admin_user)):
    """Remove withdrawal block for user"""
    result = await db.users.update_one(
        {"id": user_id},
        {"$unset": {"withdrawal_blocked_until": "", "withdraw_lock_until": ""}}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="User not found or no block to remove")
    
    logger.info(f"Admin {admin.username} unblocked withdrawal for user {user_id}")
    return {"status": "success", "message": "Withdrawal block removed"}


@admin_router.get("/multi-accounts")
async def admin_detect_multi_accounts(admin: User = Depends(get_admin_user)):
    """Detect multi-accounting using FingerprintJS visitor_id + Cloudflare Turnstile."""
    from antifraud import build_admin_report
    return await build_admin_report(db, limit=100)


# ── Мульти-аккаунты по общему IP (ip_watch.py) ──
@admin_router.get("/multi-ip")
async def admin_multi_ip(days: int = 30, min_users: int = 2, include_ignored: bool = False, q: str = "",
                         admin: User = Depends(get_admin_user)):
    import ip_watch as _ipw
    data = await _ipw.groups(db, days=max(1, min(days, 90)), min_users=min_users, include_ignored=include_ignored, q=q)
    data["settings"] = await _ipw.get_settings(db)
    return data


@admin_router.get("/multi-ip/export.csv")
async def admin_multi_ip_export(days: int = 30, min_users: int = 2, admin: User = Depends(get_admin_user)):
    import ip_watch as _ipw
    from fastapi.responses import Response as _Resp
    data = await _ipw.groups(db, days=max(1, min(days, 90)), min_users=min_users)
    fname = f"multi_accounts_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.csv"
    tz = (await _ipw.get_settings(db)).get("tz") or "UTC"
    return _Resp(content=_ipw.csv_report(data, tz), media_type="text/csv; charset=utf-8",
                 headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@admin_router.post("/multi-ip/ignore")
async def admin_multi_ip_ignore(data: dict, admin: User = Depends(get_admin_user)):
    """«Не мульти»: an IP shared by honest players (office, family, mobile operator) leaves the list and the report."""
    b = str(data.get("ip_bidx") or "").strip()
    if not b:
        raise HTTPException(status_code=400, detail="Нет IP")
    if data.get("undo"):
        await db.user_ips_ignored.delete_one({"ip_bidx": b})
    else:
        await db.user_ips_ignored.update_one({"ip_bidx": b}, {"$set": {
            "ip_bidx": b, "note": str(data.get("note") or "")[:200], "by": admin.email,
            "at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    return {"ok": True}


@admin_router.post("/multi-ip/block")
async def admin_multi_ip_block(data: dict, admin: User = Depends(get_admin_user)):
    """Block / unblock several accounts at once (admins are never blocked)."""
    ids = [str(x) for x in (data.get("user_ids") or []) if str(x).strip()][:500]
    if not ids:
        raise HTTPException(status_code=400, detail="Выберите аккаунты")
    now = datetime.now(timezone.utc).isoformat()
    if data.get("unblock"):
        r = await db.users.update_many({"id": {"$in": ids}}, {"$set": {
            "is_blocked": False, "block_reason": None, "unblocked_at": now, "unblocked_by": admin.email}})
    else:
        reason = str(data.get("reason") or "Мульти-аккаунт: несколько аккаунтов с одного IP").strip()[:300]
        r = await db.users.update_many({"id": {"$in": ids}, "is_admin": {"$ne": True}}, {"$set": {
            "is_blocked": True, "block_reason": reason, "blocked_at": now, "blocked_by": admin.email,
            "block_source": {"device": "multi_device", "group": "multi_account"}.get(data.get("source"), "multi_ip")}})
    try:
        await db.admin_audit_log.insert_one({"action": "multi_ip_unblock" if data.get("unblock") else "multi_ip_block",
                                             "admin": admin.email, "user_ids": ids, "at": now})
    except Exception:
        pass
    return {"ok": True, "changed": int(getattr(r, "modified_count", 0) or 0)}


@admin_router.put("/multi-ip/settings")
async def admin_multi_ip_settings(data: dict, admin: User = Depends(get_admin_user)):
    import ip_watch as _ipw
    try:
        return await _ipw.save_settings(db, data or {})
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e) or "Неверные настройки")


@admin_router.post("/multi-ip/send-now")
async def admin_multi_ip_send_now(admin: User = Depends(get_admin_user)):
    import ip_watch as _ipw
    res = await _ipw.send_report(db, reason="вручную")
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("reason") or "Не удалось отправить")
    return res


# ── Мульти-аккаунты по общему устройству (device_watch.py) ──
@admin_router.get("/multi-device")
async def admin_multi_device(days: int = 30, min_users: int = 2, include_ignored: bool = False, q: str = "",
                             kind: str = "all", admin: User = Depends(get_admin_user)):
    import device_watch as _dw
    return await _dw.groups(db, days=max(1, min(days, 90)), min_users=min_users, include_ignored=include_ignored, q=q,
                            kind=kind)


@admin_router.get("/multi-device/export.csv")
async def admin_multi_device_export(days: int = 30, min_users: int = 2, admin: User = Depends(get_admin_user)):
    import device_watch as _dw
    import ip_watch as _ipw
    from fastapi.responses import Response as _Resp
    data = await _dw.groups(db, days=max(1, min(days, 90)), min_users=min_users)
    fname = f"multi_devices_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.csv"
    tz = (await _ipw.get_settings(db)).get("tz") or "UTC"
    return _Resp(content=_dw.csv_report(data, tz), media_type="text/csv; charset=utf-8",
                 headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@admin_router.post("/multi-device/ignore")
async def admin_multi_device_ignore(data: dict, admin: User = Depends(get_admin_user)):
    """«Не мульти»: a device shared by honest players (a family phone) leaves the list, the report and the caps."""
    d = str(data.get("dev") or data.get("ip_bidx") or "").strip()
    if not d:
        raise HTTPException(status_code=400, detail="Нет устройства")
    if data.get("undo"):
        await db.user_devices_ignored.delete_one({"dev": d})
    else:
        await db.user_devices_ignored.update_one({"dev": d}, {"$set": {
            "dev": d, "note": str(data.get("note") or "")[:200], "by": admin.email,
            "at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    return {"ok": True}


class MultiAccountCleanup(BaseModel):
    mode: str = "older_than"   # older_than | failed_only | by_ids | all
    older_than_days: Optional[int] = 30
    event_ids: Optional[List[str]] = None
    failed_only: bool = False


@admin_router.post("/multi-accounts/cleanup")
async def admin_multi_accounts_cleanup(
    data: MultiAccountCleanup,
    admin: User = Depends(get_admin_user)
):
    """Delete anti-fraud events. Supports per-row, bulk failed, older_than, all."""
    from antifraud import cleanup_events
    return await cleanup_events(
        db,
        mode=data.mode,
        older_than_days=data.older_than_days,
        event_ids=data.event_ids,
        failed_only=data.failed_only,
    )


@admin_router.get("/user-details/{user_id}")
async def admin_get_user_details(user_id: str, admin: User = Depends(get_admin_user)):
    """Get detailed user info: credits, balance, business value"""
    user = await db.users.find_one(
        {"$or": [{"id": user_id}, {"wallet_address": user_id}, {"email": user_id}]},
        {"_id": 0, "hashed_password": 0}
    )
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    uid = user.get("id", "")
    wallet = user.get("wallet_address", "")
    
    # Get businesses
    biz_query = {"$or": [{"owner": uid}]}
    if wallet:
        biz_query["$or"].append({"owner": wallet})
    businesses = await db.businesses.find(biz_query, {"_id": 0}).to_list(50)
    
    total_biz_value = 0
    for biz in businesses:
        biz_type = biz.get("business_type", "")
        level = biz.get("level", 1)
        cfg = BUSINESSES.get(biz_type, {})
        base_cost = cfg.get("base_cost_ton", 5)
        val = base_cost
        for lvl in range(2, level + 1):
            val += base_cost * (UPGRADE_COST_MULTIPLIER ** (lvl - 1))
        total_biz_value += val
    
    # Get credits
    credit_query = {"$or": [{"borrower_id": uid}]}
    if wallet:
        credit_query["$or"].append({"borrower_wallet": wallet})
    credits = await db.credits.find(credit_query, {"_id": 0}).to_list(20)
    
    active_debt = sum(c.get("remaining", 0) for c in credits if c.get("status") in ["active", "overdue"])
    
    return {
        "user": user,
        "balance": user.get("balance_ton", 0),
        "total_business_value": round(total_biz_value, 2),
        "businesses_count": len(businesses),
        "businesses": [{
            "id": b["id"],
            "type": b.get("business_type"),
            "level": b.get("level", 1),
        } for b in businesses],
        "credits": credits,
        "active_debt": round(active_debt, 2),
        "available_withdrawal": max(0, round(user.get("balance_ton", 0) - active_debt, 2)),
        "id": uid,
        "multi_account_warning": await check_multi_account(user) if user.get("last_ip") else None
    }


@admin_router.get("/transaction/{tx_id}")
async def admin_get_transaction(tx_id: str, admin: User = Depends(get_admin_user)):
    """Get transaction by ID"""
    tx = await db.transactions.find_one({"id": tx_id}, {"_id": 0})
    if not tx:
        raise HTTPException(status_code=404, detail="Операция не найдена")
    
    # Get user info if available
    user_id = tx.get("user_id") or tx.get("owner")
    if user_id:
        user = await db.users.find_one({"$or": [{"id": user_id}, {"wallet_address": user_id}]}, {"username": 1, "_id": 0})
        if user:
            tx["user_username"] = user.get("username")
    
    return tx


@admin_router.post("/user/{user_id}/block")
async def admin_block_user(user_id: str, data: dict, admin: User = Depends(get_admin_user)):
    """Block a user"""
    reason = data.get("reason", "Нарушение правил")
    
    result = await db.users.update_one(
        {"$or": [{"id": user_id}, {"wallet_address": user_id}, {"email": user_id}]},
        {"$set": {
            "is_blocked": True,
            "block_reason": reason,
            "blocked_at": datetime.now(timezone.utc).isoformat(),
            "blocked_by": admin.email
        }}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    return {"success": True, "message": "Пользователь заблокирован"}


@admin_router.post("/user/{user_id}/unblock")
async def admin_unblock_user(user_id: str, admin: User = Depends(get_admin_user)):
    """Unblock a user"""
    result = await db.users.update_one(
        {"$or": [{"id": user_id}, {"wallet_address": user_id}, {"email": user_id}]},
        {"$set": {
            "is_blocked": False,
            "block_reason": None,
            "unblocked_at": datetime.now(timezone.utc).isoformat(),
            "unblocked_by": admin.email
        }}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    
    return {"success": True, "message": "Пользователь разблокирован"}


async def check_multi_account(user: dict) -> str:
    """Check for multi-accounting based on IP and device"""
    ip = user.get("last_ip")
    device = user.get("last_device")
    user_id = user.get("id")
    
    if not ip and not device:
        return None
    
    query = {"id": {"$ne": user_id}}
    conditions = []
    if ip:
        conditions.append({"last_ip": ip})
    if device:
        conditions.append({"last_device": device})
    
    if conditions:
        query["$or"] = conditions
    
    matching_users = await db.users.find(query, {"username": 1, "email": 1, "_id": 0}).to_list(5)
    
    if matching_users:
        usernames = [u.get("username") or u.get("email") for u in matching_users]
        return f"Совпадение с: {', '.join(usernames[:3])}"
    
    return None
