"""
B2B Partners subsystem.

Admins register B2B partners (by Telegram @username) and set two commission
rates per partner:
  - sales_percent : % of every LAND SALE made to users who joined via the
                    partner's referral link (?start=p_<code>).
  - yield_percent : % of the PROFIT earned by the partner's active referrals
                    (credited on referral trade/earn events).

Earnings accrue to the partner record (`b2b_partners.earn_total`) and to an
append-only ledger (`b2b_earnings`) used for time-windowed stats. The same
stats power the partner's in-bot panel.

M15: income never exceeds the commission the platform collected, never comes
from self-dealing (the partner's own / linked accounts), stays within the
per-period caps (per partner and per referred player) and is reversed when the
deal is refunded (reverse_earnings).
"""
import uuid
import secrets
import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional

logger = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def _clean_username(u: str) -> str:
    return (u or "").strip().lstrip("@")


# --------------------------------------------------------------------------
# Helpers used by the game backend (land-sale / yield hooks, registration tag)
# --------------------------------------------------------------------------
async def find_partner_by_code(db, code: str):
    if not code:
        return None
    return await db.b2b_partners.find_one({"partner_code": str(code).strip()}, {"_id": 0})


async def tag_user_with_partner(db, user_id: str, referral_code: str) -> bool:
    """If `referral_code` looks like a B2B partner code (`p_<code>` or `<code>`),
    attach the partner to the user. Returns True when a partner was attached."""
    if not user_id or not referral_code:
        return False
    code = str(referral_code).strip()
    if code.startswith("p_"):
        code = code[2:]
    partner = await find_partner_by_code(db, code)
    if not partner:
        return False
    await db.users.update_one(
        {"id": user_id},
        {"$set": {
            "b2b_partner_id": partner["id"],
            "b2b_partner_code": partner["partner_code"],
            "b2b_joined_at": _iso(_now()),
        }},
    )
    return True


# Payout caps (M15): per partner and per referred player, per period. The admin sets the defaults
# (admin_settings {type: "b2b_caps"}, PUT /api/admin/b2b/caps); a partner may carry its own values.
DEFAULT_CAPS = {"period_days": 30, "partner_cap_ton": 50.0, "per_user_cap_ton": 2.0}
CAPS_TYPE = "b2b_caps"


def _clean_caps(raw) -> dict:
    out = {}
    for key, default in DEFAULT_CAPS.items():
        value = (raw or {}).get(key)
        if value is None or value == "":
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{key} должен быть числом")
        if value < 0 or value != value or (key == "period_days" and not 1 <= value <= 366):
            raise HTTPException(status_code=400, detail=f"{key}: недопустимое значение")
        out[key] = int(value) if key == "period_days" else round(value, 6)
    return out


async def get_caps(db, partner: dict = None) -> dict:
    doc = await db.admin_settings.find_one({"type": CAPS_TYPE}, {"_id": 0}) or {}
    caps = {**DEFAULT_CAPS, **_clean_caps(doc)}
    caps.update(_clean_caps({k: (partner or {}).get(k) for k in ("partner_cap_ton", "per_user_cap_ton")}))
    return caps


def _period(caps: dict, now=None) -> str:
    days = int(caps["period_days"])
    epoch_day = int((now or _now()).timestamp() // 86400)
    return f"{days}d-{epoch_day // days}"


async def _reserve_cap(db, partner: dict, user_id: str, amount: float) -> tuple:
    """Take up to `amount` from the partner's and the player's budget for the current period (CAS, no overshoot
    under concurrency). Returns (granted, period)."""
    from core import wallet
    caps = await get_caps(db, partner)
    period = _period(caps)
    key = f"{partner['id']}:{period}"
    sub = "users." + wallet.digest([user_id or ""])[:24]
    await db.b2b_cap_usage.update_one({"_id": key}, {"$setOnInsert": {"partner_id": partner["id"], "period": period,
                                                                     "total": 0.0, "users": {}}}, upsert=True)
    for _ in range(8):
        row = await db.b2b_cap_usage.find_one({"_id": key}) or {}
        used = float(row.get("total") or 0)
        mine = float((row.get("users") or {}).get(sub.split(".", 1)[1]) or 0)
        granted = round(min(amount, caps["partner_cap_ton"] - used, caps["per_user_cap_ton"] - mine), 8)
        if granted <= 0:
            return 0.0, period
        guard = {"_id": key, "total": row.get("total"), sub: (row.get("users") or {}).get(sub.split(".", 1)[1])}
        if guard[sub] is None:
            guard[sub] = {"$exists": False}
        done = await db.b2b_cap_usage.update_one(guard, {"$inc": {"total": granted, sub: granted}})
        if done.modified_count:
            return granted, period
    return 0.0, period


async def _credit(db, partner_id: str, amount: float, kind: str, user_id: str = None, *, partner: dict = None,
                  ref: str = None):
    if not partner_id or not amount or amount <= 0:
        return 0.0
    partner = partner or await db.b2b_partners.find_one({"id": partner_id}) or {"id": partner_id}
    amount, period = await _reserve_cap(db, partner, user_id, round(float(amount), 8))
    if amount <= 0:
        return 0.0
    earning_id = str(uuid.uuid4())
    await db.b2b_partners.update_one(
        {"id": partner_id}, {"$inc": {"earn_total": amount}}
    )
    await db.b2b_earnings.insert_one({
        "id": earning_id,
        "partner_id": partner_id,
        "amount": amount,
        "kind": kind,
        "user_id": user_id,
        "ref": ref,
        "period": period,
        "created_at": _iso(_now()),
    })
    try:
        import ledger as _ledger
        await _ledger.record(db, "partner_commission", amount, user_id=user_id, ref=partner_id,
                             operation_id=earning_id, note=f"B2B {kind}")
    except Exception:
        from core import atomic
        if atomic.active():
            raise
    return amount


def _is_partner(user, partner):
    tid = partner.get("telegram_user_id")
    name = _clean_username(partner.get("username") or "").casefold()
    return (bool(tid) and any(str(user.get(k)) == str(tid) for k in ("telegram_user_id", "telegram_chat_id", "telegram_id"))
            or bool(name) and any(_clean_username(user.get(k) or "").casefold() == name for k in ("username", "telegram_username")))


async def _partner_accounts(db, partner):
    """The partner's own game accounts: flagged by flag_partner_user or matching his Telegram id / username."""
    ors = [{"b2b_partner_ref_id": partner["id"]}]
    tid = partner.get("telegram_user_id")
    if tid:
        ors += [{k: str(tid)} for k in ("telegram_user_id", "telegram_chat_id", "telegram_id")]
    return await db.users.find({"$or": ors}).to_list(20)


async def _linked_to_partner(db, partner, *users) -> bool:
    """Self-dealing (M15): a player who IS the partner or shares a wallet / Telegram / device with one of the
    partner's accounts (core.referral_qualification.relationship — strong signals only, never IP alone)."""
    from core.referral_qualification import relationship
    accounts = await _partner_accounts(db, partner)
    for user in users:
        if not user:
            continue
        if _is_partner(user, partner):
            return True
        for acct in accounts:
            if await relationship(db, user, acct):
                return True
    return False


async def credit_land_sale(db, buyer_user_id: str, sale_amount: float, *, ref: str = None) -> float:
    """Credit the buyer's B2B partner `sales_percent` of a land sale. No-op if the buyer has no partner or is
    linked to the partner's own accounts. Returns the credited TON amount (after the period caps)."""
    try:
        if not buyer_user_id or not sale_amount or sale_amount <= 0:
            return 0.0
        user = await db.users.find_one({"id": buyer_user_id})
        pid = (user or {}).get("b2b_partner_id")
        if not pid:
            return 0.0
        partner = await db.b2b_partners.find_one({"id": pid})
        if not partner or await _linked_to_partner(db, partner, user):
            return 0.0
        pct = float(partner.get("sales_percent") or 0)
        if pct <= 0:
            return 0.0
        return await _credit(db, pid, min(sale_amount, sale_amount * pct / 100.0), "land_sale", buyer_user_id,
                             partner=partner, ref=ref)
    except Exception as e:
        from core import atomic
        if atomic.active():
            raise
        logger.warning(f"credit_land_sale failed: {e}")
        return 0.0


async def credit_yield(db, ref_user_id: str, profit_amount: float, fee_limit: float, buyer_id: str, *,
                       ref: str = None) -> float:
    """Credit the referral's B2B partner `yield_percent` of a profit event, never above the commission the platform
    collected (`fee_limit`), never for self-dealing, within the period caps."""
    try:
        if not ref_user_id or not profit_amount or profit_amount <= 0:
            return 0.0
        user = await db.users.find_one({"id": ref_user_id})
        pid = (user or {}).get("b2b_partner_id")
        if not pid:
            return 0.0
        partner = await db.b2b_partners.find_one({"id": pid})
        if not partner:
            return 0.0
        pct = float(partner.get("yield_percent") or 0)
        if pct <= 0:
            return 0.0
        from core.referral_qualification import relationship
        buyer = await db.users.find_one({"id": buyer_id})
        if not buyer or await relationship(db, user, buyer) or await _linked_to_partner(db, partner, user, buyer):
            return 0.0
        return await _credit(db, pid, min(fee_limit, profit_amount * pct / 100.0), "yield", ref_user_id,
                             partner=partner, ref=ref)
    except Exception as e:
        from core import atomic
        if atomic.active():
            raise
        logger.warning(f"credit_yield failed: {e}")
        return 0.0


async def reverse_earnings(db, *, ref: str, reason: str) -> float:
    """A refunded / cancelled deal takes back the partner income it created (once per earning): earn_total goes
    down, the period budget is released, a negative b2b_earnings row and a `partner_reversal` posting are written."""
    if not ref:
        return 0.0
    from core import wallet
    total = 0.0
    async for row in db.b2b_earnings.find({"ref": ref, "amount": {"$gt": 0}, "reversed": {"$ne": True}}):
        claimed = await db.b2b_earnings.update_one({"_id": row["_id"], "reversed": {"$ne": True}},
                                                   {"$set": {"reversed": True, "reversed_at": _iso(_now()),
                                                             "reversal_reason": reason}})
        if not claimed.modified_count:
            continue
        amount = float(row["amount"])
        await db.b2b_partners.update_one({"id": row["partner_id"]}, {"$inc": {"earn_total": -amount}})
        if row.get("period"):
            sub = "users." + wallet.digest([row.get("user_id") or ""])[:24]
            await db.b2b_cap_usage.update_one({"_id": f"{row['partner_id']}:{row['period']}"},
                                              {"$inc": {"total": -amount, sub: -amount}})
        await db.b2b_earnings.insert_one({"id": str(uuid.uuid4()), "partner_id": row["partner_id"], "amount": -amount,
                                          "kind": "reversal", "user_id": row.get("user_id"), "ref": ref,
                                          "reverses": row["id"], "reason": reason, "created_at": _iso(_now())})
        try:
            import ledger as _ledger
            await _ledger.record(db, "partner_reversal", amount, user_id=row.get("user_id"), ref=row["id"],
                                 operation_id="reversal:" + row["id"], note=f"B2B reversal: {reason}")
        except Exception:
            logger.warning("partner reversal ledger failed for %s", row.get("id"))
        total += amount
    return round(total, 8)


async def _sum_earn(db, partner_id: str, since_iso: str = None, kind: str = None) -> float:
    match = {"partner_id": partner_id}
    if since_iso:
        match["created_at"] = {"$gte": since_iso}
    if kind:
        match["kind"] = kind
    cur = db.b2b_earnings.aggregate([
        {"$match": match},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ])
    docs = await cur.to_list(length=1)
    return round(float(docs[0]["total"]), 8) if docs else 0.0


async def compute_partner_stats(db, partner: dict) -> dict:
    pid = partner["id"]
    now = _now()
    iso_24h = _iso(now - timedelta(hours=24))
    iso_7d = _iso(now - timedelta(days=7))
    iso_30d = _iso(now - timedelta(days=30))
    iso_today = _iso(now.replace(hour=0, minute=0, second=0, microsecond=0))

    total_users = await db.users.count_documents({"b2b_partner_id": pid})
    users_24h = await db.users.count_documents({"b2b_partner_id": pid, "b2b_joined_at": {"$gte": iso_24h}})
    users_7d = await db.users.count_documents({"b2b_partner_id": pid, "b2b_joined_at": {"$gte": iso_7d}})
    users_30d = await db.users.count_documents({"b2b_partner_id": pid, "b2b_joined_at": {"$gte": iso_30d}})
    active_users_7d = await db.users.count_documents({"b2b_partner_id": pid, "last_login": {"$gte": iso_7d}})

    earn_today = await _sum_earn(db, pid, iso_today)
    earn_7d = await _sum_earn(db, pid, iso_7d)
    earn_30d = await _sum_earn(db, pid, iso_30d)
    earn_total = round(float(partner.get("earn_total") or 0), 8)

    return {
        "total_users": total_users,
        "active_users_7d": active_users_7d,
        "users_24h": users_24h,
        "users_7d": users_7d,
        "users_30d": users_30d,
        "earn_today": earn_today,
        "earn_7d": earn_7d,
        "earn_30d": earn_30d,
        "earn_total": earn_total,
    }


def build_partner_panel_text(partner: dict, stats: dict, bot_username: str = "gramcity_games_bot") -> str:
    code = partner.get("partner_code", "")
    return (
        f"🤝 **Панель B2B-Партнера: {code}**\n"
        f"🔗 **Ваша реферальная ссылка:** `https://t.me/{bot_username}?start=p_{code}`\n\n"
        f"📊 **Аудитория и Активность:**\n"
        f"• Всего переходов/игроков: **{stats['total_users']}**\n"
        f"• Активных (за 7 дней): **{stats['active_users_7d']}**\n\n"
        f"👥 **Новые игроки:**\n"
        f"• За 24 часа: **+{stats['users_24h']}**\n"
        f"• За неделю: **+{stats['users_7d']}**\n"
        f"• За месяц: **+{stats['users_30d']}**\n\n"
        f"💰 **Ваш доход (RevShare {partner.get('sales_percent', 0)}% + "
        f"Yield {partner.get('yield_percent', 0)}%):**\n"
        f"• За сегодня: **{stats['earn_today']} GRAM**\n"
        f"• За неделю: **{stats['earn_7d']} GRAM**\n"
        f"• За месяц: **{stats['earn_30d']} GRAM**\n"
        f"💎 **Всего заработано: {stats['earn_total']} GRAM**\n\n"
        f"🆔 Ваш Partner ID: `{partner.get('id', '')}`"
    )


async def get_partner_for_telegram(db, telegram_user_id=None, username=None):
    """Match a Telegram user to a B2B partner (by telegram_user_id or @username)."""
    if telegram_user_id:
        p = await db.b2b_partners.find_one({"telegram_user_id": str(telegram_user_id)}, {"_id": 0})
        if p:
            return p
    uname = _clean_username(username)
    if uname:
        return await db.b2b_partners.find_one(
            {"username": {"$regex": f"^{uname}$", "$options": "i"}}, {"_id": 0}
        )
    return None


async def is_user_b2b_partner(db, user: dict) -> bool:
    """Return True if the given user document corresponds to a B2B partner
    (matched by telegram user id or username)."""
    if not user:
        return False
    if user.get("b2b_is_partner"):
        return True
    tg_id = user.get("telegram_chat_id") or user.get("telegram_user_id")
    uname = _clean_username(user.get("telegram_username") or user.get("username") or "")
    p = await get_partner_for_telegram(db, telegram_user_id=tg_id, username=uname)
    return p is not None


async def flag_partner_user(db, partner: dict) -> Optional[str]:
    """Find the user record that belongs to this partner (by tg_user_id or
    username) and set ``b2b_is_partner: True`` so leaderboards/rallies can
    exclude the partner from competitive lists. Returns the user id or None."""
    if not partner:
        return None
    filters = []
    tg = partner.get("telegram_user_id")
    if tg:
        filters.append({"telegram_chat_id": str(tg)})
    uname = _clean_username(partner.get("username") or "")
    if uname:
        filters.append({"telegram_username": {"$regex": f"^{uname}$", "$options": "i"}})
        filters.append({"username": {"$regex": f"^{uname}$", "$options": "i"}})
    if not filters:
        return None
    user = await db.users.find_one({"$or": filters}, {"_id": 0, "id": 1})
    if not user:
        return None
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"b2b_is_partner": True, "b2b_partner_ref_id": partner.get("id")}},
    )
    # Drop the referral rally leaderboard cache so the partner disappears
    # from /api/promo/referral-rally/leaderboard immediately (TTL is 60s).
    try:
        from promo_service import invalidate_leaderboard_cache
        invalidate_leaderboard_cache()
    except Exception:
        pass
    return user.get("id")


async def unflag_partner_user(db, partner_id: str):
    """Remove the b2b_is_partner flag when a partner is deleted."""
    if not partner_id:
        return
    await db.users.update_many(
        {"b2b_partner_ref_id": partner_id},
        {"$unset": {"b2b_is_partner": "", "b2b_partner_ref_id": ""}},
    )
    try:
        from promo_service import invalidate_leaderboard_cache
        invalidate_leaderboard_cache()
    except Exception:
        pass


# --------------------------------------------------------------------------
# Admin API
# --------------------------------------------------------------------------
class PartnerCreate(BaseModel):
    username: str
    sales_percent: float = 0.0
    yield_percent: float = 0.0
    telegram_user_id: Optional[str] = None
    partner_cap_ton: Optional[float] = None      # payout cap per period for this partner (None = the default)
    per_user_cap_ton: Optional[float] = None     # payout cap per referred player per period (None = the default)


class PartnerUpdate(BaseModel):
    username: Optional[str] = None
    sales_percent: Optional[float] = None
    yield_percent: Optional[float] = None
    telegram_user_id: Optional[str] = None
    partner_cap_ton: Optional[float] = None
    per_user_cap_ton: Optional[float] = None


class CapsUpdate(BaseModel):
    period_days: Optional[int] = None
    partner_cap_ton: Optional[float] = None
    per_user_cap_ton: Optional[float] = None


def _validate_pct(v, field):
    if v is None:
        return None
    v = float(v)
    if v < 0 or v > 100:
        raise HTTPException(status_code=400, detail=f"{field} должен быть в диапазоне 0..100")
    return v


def create_b2b_router(db, admin_dependency):
    router = APIRouter(prefix="/api/admin/b2b", tags=["b2b-partners"])

    @router.get("/caps")
    async def read_caps(admin=Depends(admin_dependency)):
        return {"caps": await get_caps(db), "defaults": DEFAULT_CAPS}

    @router.put("/caps")
    async def write_caps(data: CapsUpdate, admin=Depends(admin_dependency)):
        caps = _clean_caps(data.dict())
        if not caps:
            raise HTTPException(status_code=400, detail="Нет полей для обновления")
        await db.admin_settings.update_one({"type": CAPS_TYPE}, {"$set": {"type": CAPS_TYPE, **caps}}, upsert=True)
        return {"caps": await get_caps(db)}

    @router.get("/partners")
    async def list_partners(admin=Depends(admin_dependency)):
        partners = await db.b2b_partners.find({}, {"_id": 0}).sort("created_at", -1).to_list(length=1000)
        out = []
        for p in partners:
            stats = await compute_partner_stats(db, p)
            out.append({
                "partner_id": p["id"],
                "partner_code": p["partner_code"],
                "username": p.get("username", ""),
                "telegram_user_id": p.get("telegram_user_id"),
                "sales_percent": p.get("sales_percent", 0),
                "yield_percent": p.get("yield_percent", 0),
                "partner_cap_ton": p.get("partner_cap_ton"),
                "per_user_cap_ton": p.get("per_user_cap_ton"),
                "caps": await get_caps(db, p),
                "referral_link": f"https://t.me/gramcity_games_bot?start=p_{p['partner_code']}",
                "created_at": p.get("created_at"),
                "stats": stats,
            })
        return {"partners": out}

    @router.post("/partners")
    async def create_partner(data: PartnerCreate, admin=Depends(admin_dependency)):
        username = _clean_username(data.username)
        if not username:
            raise HTTPException(status_code=400, detail="Укажите username партнёра")
        _validate_pct(data.sales_percent, "sales_percent")
        _validate_pct(data.yield_percent, "yield_percent")
        # Unique-ish partner code
        code = secrets.token_hex(4)
        while await db.b2b_partners.find_one({"partner_code": code}):
            code = secrets.token_hex(4)
        doc = {
            "id": str(uuid.uuid4()),
            "partner_code": code,
            "username": username,
            "telegram_user_id": (str(data.telegram_user_id).strip() if data.telegram_user_id else None),
            "sales_percent": round(float(data.sales_percent or 0), 4),
            "yield_percent": round(float(data.yield_percent or 0), 4),
            "earn_total": 0.0,
            **_clean_caps({"partner_cap_ton": data.partner_cap_ton, "per_user_cap_ton": data.per_user_cap_ton}),
            "created_at": _iso(_now()),
        }
        await db.b2b_partners.insert_one(doc.copy())
        # Flag matching user as a B2B partner so they don't show up in
        # leaderboard / referral rally lists.
        try:
            await flag_partner_user(db, doc)
        except Exception as _e:
            logger.debug(f"flag_partner_user (create) failed: {_e}")
        return {"status": "ok", "partner_id": doc["id"], "partner_code": code,
                "referral_link": f"https://t.me/gramcity_games_bot?start=p_{code}"}

    @router.patch("/partners/{partner_id}")
    async def update_partner(partner_id: str, data: PartnerUpdate, admin=Depends(admin_dependency)):
        updates = {}
        if data.username is not None:
            u = _clean_username(data.username)
            if not u:
                raise HTTPException(status_code=400, detail="username не может быть пустым")
            updates["username"] = u
        if data.sales_percent is not None:
            updates["sales_percent"] = round(_validate_pct(data.sales_percent, "sales_percent"), 4)
        if data.yield_percent is not None:
            updates["yield_percent"] = round(_validate_pct(data.yield_percent, "yield_percent"), 4)
        if data.telegram_user_id is not None:
            updates["telegram_user_id"] = str(data.telegram_user_id).strip() or None
        updates.update(_clean_caps({"partner_cap_ton": data.partner_cap_ton, "per_user_cap_ton": data.per_user_cap_ton}))
        if not updates:
            raise HTTPException(status_code=400, detail="Нет полей для обновления")
        res = await db.b2b_partners.update_one({"id": partner_id}, {"$set": updates})
        if res.matched_count == 0:
            raise HTTPException(status_code=404, detail="Партнёр не найден")
        # If username/telegram_user_id changed, re-flag the matching user (may
        # be a different one now).
        if "username" in updates or "telegram_user_id" in updates:
            try:
                await unflag_partner_user(db, partner_id)
                p_now = await db.b2b_partners.find_one({"id": partner_id}, {"_id": 0})
                if p_now:
                    await flag_partner_user(db, p_now)
            except Exception as _e:
                logger.debug(f"re-flag partner user (patch) failed: {_e}")
        return {"status": "ok"}

    @router.delete("/partners/{partner_id}")
    async def delete_partner(partner_id: str, admin=Depends(admin_dependency)):
        res = await db.b2b_partners.delete_one({"id": partner_id})
        if res.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Партнёр не найден")
        # Detach users (keep their history but drop the link)
        await db.users.update_many(
            {"b2b_partner_id": partner_id},
            {"$unset": {"b2b_partner_id": "", "b2b_partner_code": ""}},
        )
        # Also remove the b2b_is_partner flag from the ex-partner's user record
        try:
            await unflag_partner_user(db, partner_id)
        except Exception as _e:
            logger.debug(f"unflag_partner_user (delete) failed: {_e}")
        return {"status": "ok"}

    @router.get("/partners/{partner_id}/panel")
    async def partner_panel(partner_id: str, admin=Depends(admin_dependency)):
        p = await db.b2b_partners.find_one({"id": partner_id}, {"_id": 0})
        if not p:
            raise HTTPException(status_code=404, detail="Партнёр не найден")
        stats = await compute_partner_stats(db, p)
        return {"panel_text": build_partner_panel_text(p, stats), "stats": stats}

    return router
