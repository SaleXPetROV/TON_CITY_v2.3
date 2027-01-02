"""Admin: the data panel."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel

from business_config import get_production, get_consumption_breakdown
from core import ttl_cache
from api.access import get_admin_user, get_current_user
from api.base import db, logger, resolve_business_config
from api.catalog import translate_resource_name
from api.models import User

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


# ==================== ADMIN DATA PANEL ====================

@admin_router.get("/players/search")
async def admin_search_players(request: Request, admin: User = Depends(get_admin_user)):
    """Players list for «Данные» → «Игроки»: 100 per page (?skip=&limit=), search, filters and sorting —
    see admin_players_query.py for the parameters."""
    import admin_players_query as _apq
    return await _apq.search_players(db, dict(request.query_params))


@admin_router.get("/players/filter-options")
async def admin_players_filter_options(admin: User = Depends(get_admin_user)):
    import admin_players_query as _apq
    return await ttl_cache.ready("admin:filter_options", 60, lambda: _apq.filter_options(db), owner=db)


@admin_router.get("/players/{player_id}")
async def admin_get_player_details(player_id: str, admin: User = Depends(get_admin_user)):
    """Get FULL player data including businesses, plots, wallet, devices"""
    user = await db.users.find_one(
        {"$or": [
            {"id": player_id},
            {"wallet_address": player_id},
            {"username": player_id},
            {"email": player_id},
        ]},
        {"_id": 0}
    )
    if not user:
        raise HTTPException(status_code=404, detail="Player not found")
    
    # Never leak credential material off the server, even to admins.
    for _secret in ("hashed_password", "password", "password_hash",
                    "totp_secret", "two_factor_secret"):
        user.pop(_secret, None)

    uid = user.get("id") or user.get("wallet_address")
    
    # Get player's businesses
    businesses = await db.businesses.find(
        {"owner": uid}, {"_id": 0}
    ).to_list(50)

    # Enrich each business with its production/consumption breakdown (per day),
    # so the admin panel can show WHAT and HOW MUCH each business produces and
    # consumes when a business row is expanded.
    def _res_entry(rid, amount):
        return {
            "resource": rid,
            "name": translate_resource_name(rid) if rid else rid,
            "per_day": round(float(amount or 0), 3),
        }

    for _b in businesses:
        try:
            _btype = _b.get("business_type", "") or ""
            _lvl = int(_b.get("level", 1) or 1)
            _cfg = resolve_business_config(_btype) or {}
            _prod_res = _cfg.get("produces")
            _prod_amt = get_production(_btype, _lvl)
            _b["produces_detail"] = [_res_entry(_prod_res, _prod_amt)] if _prod_res else []
            _cons_bd = get_consumption_breakdown(_btype, _lvl) or {}
            _b["consumes_detail"] = [_res_entry(r, a) for r, a in _cons_bd.items()]
        except Exception as _e:
            logger.warning(f"admin player details: production enrich failed for biz {_b.get('id')}: {_e}")
            _b.setdefault("produces_detail", [])
            _b.setdefault("consumes_detail", [])
    
    # Get player's plots
    plots = await db.plots.find(
        {"owner": uid}, {"_id": 0}
    ).to_list(50)
    
    # Get player's device info
    device_fp = user.get("device_fingerprint", "")
    same_device_accounts = []
    is_multi = False
    
    if device_fp:
        same_device = await db.users.find(
            {"device_fingerprint": device_fp, "id": {"$ne": uid}},
            {"_id": 0, "id": 1, "username": 1, "display_name": 1, "wallet_address": 1, "created_at": 1}
        ).to_list(20)
        same_device_accounts = same_device
        is_multi = len(same_device) > 0
    
    # Transactions
    recent_txs = await db.transactions.find(
        {"$or": [{"user_wallet": uid}, {"user_id": uid}]},
        {"_id": 0}
    ).sort("created_at", -1).limit(20).to_list(20)

    # Referral count (users referred by this player) — across all referral fields
    referral_count = await db.users.count_documents(_referrer_match(uid))

    # Who referred THIS player (if anyone). Read any of the referral fields.
    referrer_info = None
    _my_referrer_id = (user.get("referrerId") or user.get("partner_ref_id")
                       or user.get("ref_by"))
    if _my_referrer_id:
        _ref_doc = await db.users.find_one(
            {"id": str(_my_referrer_id)},
            {"_id": 0, "id": 1, "username": 1, "display_name": 1, "email": 1, "wallet_address": 1},
        )
        if _ref_doc:
            referrer_info = {
                "id": _ref_doc.get("id"),
                "username": _ref_doc.get("username"),
                "display_name": _ref_doc.get("display_name") or _ref_doc.get("username"),
                "email": _ref_doc.get("email"),
                "wallet_address": _ref_doc.get("wallet_address"),
            }
        else:
            # Referrer id stored but user no longer exists — still surface the id.
            referrer_info = {"id": str(_my_referrer_id), "username": None, "display_name": None}

    # Telegram binding info + telegram language (from telegram_mappings)
    tg_chat_id = user.get("telegram_chat_id") or user.get("telegram_id")
    telegram_linked = bool(tg_chat_id)
    telegram_language = None
    if tg_chat_id:
        mapping = await db.telegram_mappings.find_one(
            {"chat_id": str(tg_chat_id)},
            {"_id": 0, "language": 1, "tg_language_code": 1},
        )
        if mapping:
            telegram_language = mapping.get("language") or mapping.get("tg_language_code")

    return {
        "user": user,
        "businesses": businesses,
        "businesses_count": len(businesses),
        "plots": plots,
        "plots_count": len(plots),
        "recent_transactions": recent_txs,
        "device_fingerprint": device_fp,
        "same_device_accounts": same_device_accounts,
        "is_multi_account": is_multi,
        "multi_account_warning": "МУЛЬТИАККАУНТ!!!" if is_multi else None,
        # --- Added for admin panel: referrals + language + telegram ---
        "referral_count": referral_count,
        "referrer": referrer_info,
        "language": user.get("language") or "—",
        "telegram_linked": telegram_linked,
        "telegram_chat_id": str(tg_chat_id) if tg_chat_id else None,
        "telegram_language": telegram_language,
    }


def _infer_registration_method(user: dict) -> str:
    """Determine how a user registered.
    Uses the stored `registration_method` when present, otherwise infers it
    from the account shape (Google id / wallet without password / email)."""
    method = user.get("registration_method")
    if method in ("email", "google", "ton", "telegram"):
        return method
    if user.get("google_id"):
        return "google"
    if user.get("telegram_id") or user.get("telegram_user_id") or user.get("telegram_chat_id"):
        return "telegram"
    if user.get("wallet_address") and not user.get("hashed_password"):
        return "ton"
    return "email"


@admin_router.get("/registrations")
async def admin_registrations(admin: User = Depends(get_admin_user)):
    """Registration report: overall stats by method + per-user rows.

    Also returns `language_stats`: for every project language, how many users
    have it set. Counts BOTH the in-app language (users.language) AND the
    language chosen inside the Telegram bot (telegram_mappings.language, with a
    fallback to the client's tg_language_code)."""
    users_list = await db.users.find(
        {},
        {
            "_id": 0, "id": 1, "username": 1, "display_name": 1, "email": 1,
            "wallet_address": 1, "google_id": 1, "hashed_password": 1,
            "registration_method": 1, "created_at": 1, "language": 1,
            "telegram_id": 1, "telegram_user_id": 1, "telegram_chat_id": 1,
            "last_ip": 1, "last_device": 1, "last_browser": 1,
        },
    ).sort("created_at", -1).to_list(2000)

    stats = {"email": 0, "google": 0, "ton": 0, "telegram": 0, "total": 0}
    rows = []
    # language_stats[code] = {"app": <in-app users>, "bot": <telegram-bot users>}
    language_stats: dict = {}

    def _norm_lang(code):
        if not code:
            return None
        base = str(code).strip().lower().split("-")[0]
        return base or None

    def _bump(code, bucket):
        code = _norm_lang(code) or "unknown"
        language_stats.setdefault(code, {"app": 0, "bot": 0})
        language_stats[code][bucket] += 1

    for u in users_list:
        method = _infer_registration_method(u)
        stats[method] = stats.get(method, 0) + 1
        stats["total"] += 1
        _bump(u.get("language"), "app")
        rows.append({
            "id": u.get("id"),
            "username": u.get("username"),
            "display_name": u.get("display_name") or u.get("username"),
            "email": u.get("email"),
            "wallet_address": u.get("wallet_address"),
            "method": method,
            "created_at": u.get("created_at"),
            "ip": u.get("last_ip") or "Не определено",
            "device": u.get("last_device") or "Не определено",
            "browser": u.get("last_browser") or "Не определено",
        })

    # Telegram bot users — language chosen in the bot, or the client locale.
    try:
        async for m in db.telegram_mappings.find(
            {}, {"_id": 0, "language": 1, "tg_language_code": 1}
        ):
            _bump(m.get("language") or m.get("tg_language_code"), "bot")
    except Exception as e:
        logger.warning(f"language_stats: telegram_mappings scan failed: {e}")

    return {"stats": stats, "registrations": rows, "language_stats": language_stats}


def _referrer_match(user_id: str) -> dict:
    """Match every user attributed to `user_id` via ANY referral field. Telegram
    signups historically stored only `ref_by`/`partner_ref_id` while email/Google
    signups store `referrerId`; counting all of them keeps referral totals right.
    The player himself never counts (he may have opened his own link)."""
    rid = str(user_id)
    return {"$or": [{f: rid} for f in ("referrerId", "partner_ref_id", "ref_by")], "id": {"$ne": rid}}


async def _build_referral_list(user_id: str):
    """Return (count, total_earned_ton, [{username, earned_ton}]) for a referrer id."""
    referred = await db.users.find(
        _referrer_match(user_id),
        {"_id": 0, "username": 1, "display_name": 1, "contributedToReferrer": 1},
    ).sort("contributedToReferrer", -1).to_list(1000)
    rows = [
        {
            "username": r.get("display_name") or r.get("username") or "—",
            "earned_ton": float(r.get("contributedToReferrer", 0) or 0),
            "earned_city": round(float(r.get("contributedToReferrer", 0) or 0) * 1000, 2),
        }
        for r in referred
    ]
    total_earned = round(sum(r["earned_ton"] for r in rows), 6)
    return len(rows), total_earned, rows


@api_router.get("/referrals/me")
async def get_my_referrals(current_user: User = Depends(get_current_user)):
    """Player-facing referral summary: my referral id/link data + list of invitees."""
    # Build an $or of ONLY non-empty identifiers — a null wallet_address/email
    # would otherwise match unrelated docs (e.g. the first email-only user).
    _id_or = []
    if getattr(current_user, "id", None):
        _id_or.append({"id": current_user.id})
    if getattr(current_user, "email", None):
        _id_or.append({"email": current_user.email})
    if getattr(current_user, "wallet_address", None):
        _id_or.append({"wallet_address": current_user.wallet_address})
    if not _id_or:
        raise HTTPException(status_code=404, detail="User not found")
    me = await db.users.find_one(
        {"$or": _id_or},
        {"_id": 0, "id": 1, "totalEarnedFromReferrals": 1},
    )
    if not me:
        raise HTTPException(status_code=404, detail="User not found")

    my_id = me.get("id")
    count, total_earned_ton, rows = await _build_referral_list(my_id)
    # The referral link opens the game as a Telegram Mini App (t.me/<bot>[/<app>]?startapp=<id>) — on every device,
    # not the website in a browser (core/ref_links.py). The web path stays for the rare case without a bot.
    tg_link = ""
    try:
        from core.ref_links import miniapp_base
        _base = await miniapp_base(db)
        if _base:
            tg_link = f"{_base}{'&' if '?' in _base else '?'}startapp={my_id}"
    except Exception:
        tg_link = ""

    return {
        "referral_id": my_id,
        "referral_path": f"/?ref={my_id}",
        "telegram_link": tg_link,
        "count": count,
        "total_earned_ton": total_earned_ton,
        "total_earned_city": round(total_earned_ton * 1000, 2),
        "referrals": rows,
    }


@admin_router.get("/players/{player_id}/referrals")
async def admin_get_player_referrals(player_id: str, admin: User = Depends(get_admin_user)):
    """Admin view of a player's referral data: count, referral link id + invitees."""
    user = await db.users.find_one(
        {"$or": [
            {"id": player_id},
            {"wallet_address": player_id},
            {"username": player_id},
            {"email": player_id},
        ]},
        {"_id": 0, "id": 1, "username": 1, "totalEarnedFromReferrals": 1},
    )
    if not user:
        raise HTTPException(status_code=404, detail="Player not found")

    uid = user.get("id")
    count, total_earned_ton, rows = await _build_referral_list(uid)

    return {
        "referral_id": uid,
        "referral_path": f"/?ref={uid}",
        "count": count,
        "total_earned_ton": total_earned_ton,
        "total_earned_city": round(total_earned_ton * 1000, 2),
        "referrals": rows,
    }


class SetReferrerRequest(BaseModel):
    referrer_id: str


@admin_router.post("/players/{player_id}/referrer")
async def admin_set_player_referrer(
    player_id: str, data: SetReferrerRequest, admin: User = Depends(get_admin_user)
):
    """Assign or change the referrer of a player.

    Sets `referrerId`, `partner_ref_id` and `ref_by` on the target user so the
    referral is attributed to the new referrer EVERYWHERE (player referral list,
    admin referrals data section, partner metrics). Changing automatically moves
    the referral off the previous referrer, since all counts are computed by
    querying these fields."""
    user = await db.users.find_one(
        {"$or": [
            {"id": player_id},
            {"wallet_address": player_id},
            {"username": player_id},
            {"email": player_id},
        ]},
        {"_id": 0, "id": 1, "username": 1},
    )
    if not user:
        raise HTTPException(status_code=404, detail="Игрок не найден")
    target_id = user.get("id")

    new_ref_id = (data.referrer_id or "").strip()
    if not new_ref_id:
        raise HTTPException(status_code=400, detail="Не указан реферер")
    if new_ref_id == target_id:
        raise HTTPException(status_code=400, detail="Пользователь не может быть реферером самому себе")

    referrer = await db.users.find_one(
        {"id": new_ref_id}, {"_id": 0, "id": 1, "username": 1, "display_name": 1}
    )
    if not referrer:
        raise HTTPException(status_code=404, detail="Реферер не найден")

    set_fields = {
        "referrerId": new_ref_id,
        "partner_ref_id": new_ref_id,
        "ref_by": new_ref_id,
    }
    # Anchor partner join moment if this is the first attribution.
    if not user.get("partner_joined_at"):
        set_fields["partner_joined_at"] = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"id": target_id}, {"$set": set_fields})

    # Keep the referral rally / admin leaderboard cache fresh.
    try:
        from promo_service import invalidate_leaderboard_cache
        invalidate_leaderboard_cache()
    except Exception:
        pass

    logger.info(
        "Admin %s set referrer of %s -> %s",
        admin.username or admin.email, target_id, new_ref_id,
    )
    return {
        "status": "ok",
        "player_id": target_id,
        "referrer": {
            "id": referrer.get("id"),
            "username": referrer.get("username"),
            "display_name": referrer.get("display_name") or referrer.get("username"),
        },
    }


@admin_router.post("/players/{player_id}/update")
async def admin_update_player(player_id: str, updates: dict, admin: User = Depends(get_admin_user)):
    """Update player data (admin override)"""
    if any(k in updates for k in ("balance_ton","bonus_balance","resources")):
        raise HTTPException(409,"use_admin_adjustment")
    allowed_fields = ["display_name","level","experience","is_banned"]
    
    update_data = {}
    for key, value in updates.items():
        if key in allowed_fields:
            update_data[key] = value
    
    if not update_data:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    
    update_data["admin_modified_at"] = datetime.now(timezone.utc).isoformat()
    update_data["admin_modified_by"] = admin.username or admin.email
    
    result = await db.users.update_one(
        {"$or": [{"id": player_id}, {"wallet_address": player_id}]},
        {"$set": update_data}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Player not found")
    
    # Log admin action
    await db.admin_logs.insert_one({
        "action": "player_update",
        "player_id": player_id,
        "changes": update_data,
        "admin": admin.username or admin.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    
    return {"status": "updated", "changes": update_data}
