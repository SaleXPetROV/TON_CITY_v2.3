"""Level-0 (test) business 3-day lease + 48h market-lot soft-expiration.

Lifecycle additions on top of ``zero_business.py``:
  * A claimed level-0 business carries ``expires_at`` = claim_time + 3 days.
  * 12h before expiry the owner gets a localized "lease expiring" notice.
  * 22:00 МСК on lease days 1-2: a lease vs. ownership card; at the end: the lease report (lease_report.py).
  * At expiry the business is removed, its plot becomes free again, the auto
    marketplace lot is delisted and all the owner's active resource orders tied
    to it are cancelled (resources returned). The bonus the owner earned while
    holding it (`lease_bonus_earned`, counted by zero_business.note_lease_bonus)
    is taken back with it, at most what the bonus balance still holds; gifts,
    quests, referrals and promo bonus stay. The owner then gets a notice.
  * Any resource lot that sits unsold on the market for >= 48h is auto-cancelled
    and its resources returned to the seller with a "goods returned" notice.
"""
import logging
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

ZERO_LEASE_DAYS = 3
# Пороги напоминаний об окончании аренды (в часах до истечения): за 24ч, 12ч и 3ч.
ZERO_LEASE_WARN_THRESHOLDS = [24, 12, 2]   # the guide: 24 h, 12 h and 2 h before the lease ends
ZERO_LEASE_WARN_HOURS = 12  # для обратной совместимости (текст/старые вызовы)
MARKET_LOT_MAX_HOURS = 48
_KITS_MIGRATED = False


def _now():
    return datetime.now(timezone.utc)


def _parse_iso(v):
    if not v:
        return None
    try:
        s = str(v).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def compute_expires_at(now=None) -> str:
    now = now or _now()
    return (now + timedelta(days=ZERO_LEASE_DAYS)).isoformat()


def _biz_name(business: dict, lang: str) -> str:
    from business_config import BUSINESSES, BUSINESS_KEY_MAP
    bt = business.get("business_type")
    cfg = BUSINESSES.get(BUSINESS_KEY_MAP.get(bt, bt)) or BUSINESSES.get(bt) or {}
    names = cfg.get("name", {}) or {}
    return names.get(lang) or names.get("en") or names.get("ru") or bt


def _res_name(resource: str, lang: str) -> str:
    from core.notif_i18n import resource_label  # in-game name in all 9 languages
    return resource_label(resource, lang, icon=False)


async def _find_owner_user(db, business: dict):
    owner = business.get("owner")
    if not owner:
        return None
    return await db.users.find_one(
        {"$or": [{"id": owner}, {"wallet_address": owner}]}, {"_id": 0}
    )


# ─────────────────────────── 3-day lease job ────────────────────────────────

def zero_upgrade_cost_ton(business: dict) -> float:
    """Price of upgrading a level-0 business to level 1 (paid from the REAL
    balance) — same formula as routes/business_mgmt.py upgrade."""
    try:
        from business_config import BUSINESSES
        cfg = BUSINESSES.get(business.get("business_type"), {})
    except Exception:
        cfg = {}
    return round(float(business.get("zero_map_price") or cfg.get("base_cost_ton") or cfg.get("price_ton") or 0), 4)


UPGRADE_BUTTON = {
    "en": "⬆️ Upgrade to level 1 for {cost} GRAM",
    "ru": "⬆️ Улучшить до 1 уровня за {cost} GRAM",
}


async def _upgrade_button(db, lang: str, cost_ton: float):
    """Inline Telegram button that opens the app on the upgrade offer.
    en/ru by hand; other languages via LibreTranslate (cached), else English."""
    try:
        from core.notify import resolve_miniapp_url
        url = await resolve_miniapp_url(db)
    except Exception:
        url = None
    if not url:
        return None
    tpl = UPGRADE_BUTTON.get(lang)
    if not tpl:
        tpl = UPGRADE_BUTTON["en"]
        try:
            import smart_notify
            if smart_notify._DB is None:
                smart_notify.init(db)
            # cached per language in smart_notif_i18n; {cost} is protected
            tpl = await smart_notify._translate_word(UPGRADE_BUTTON["en"], lang) or tpl
            if "{cost}" not in tpl:
                tpl = UPGRADE_BUTTON["en"]
        except Exception:
            pass
    sep = "&" if "?" in url else "?"
    return {"inline_keyboard": [[{"text": tpl.format(cost=cost_ton), "url": f"{url}{sep}startapp=my_businesses"}]]}


async def process_zero_lease(db) -> dict:
    """Напоминания за 24ч/12ч/3ч до конца аренды; удаление бизнеса + освобождение
    участка по истечении. Перед проходом возвращает в работу ошибочно изъятые,
    но ещё арендованные бизнесы 0-го уровня."""
    now = _now()
    warned = 0
    expired = 0

    # 0) Восстановить в работу бизнесы 0-го уровня, которые были ошибочно изъяты
    #    (например, старым джобом неактивности), но аренда ещё действует.
    restored = await restore_wrongly_seized_zero_leases(db)
    global _KITS_MIGRATED
    if not _KITS_MIGRATED:              # a one-off move of old practice kits: once per process
        try:
            await migrate_practice_kits(db)
            _KITS_MIGRATED = True
        except Exception as e:  # noqa: BLE001
            logger.error(f"process_zero_lease kit migration failed: {e}")

    cursor = db.businesses.find({
        "level": 0,
        "is_zero_business": True,
        "is_trial": {"$ne": True},
        "expires_at": {"$ne": None},
    })
    async for biz in cursor:
        exp = _parse_iso(biz.get("expires_at"))
        if not exp:
            continue
        if exp <= now:
            try:
                if await _expire_zero_business(db, biz):
                    expired += 1
            except Exception as e:
                logger.error(f"process_zero_lease expire failed for {biz.get('id')}: {e}")
            continue
        # 22:00 МСК on lease days 1 and 2: the lease vs. ownership card (lease_report.py)
        try:
            import lease_report
            if lease_report.evening_day(biz, now):
                owner_doc = await _find_owner_user(db, biz)
                if owner_doc:
                    await lease_report.send_evening(db, biz, owner_doc, now)
        except Exception as e:  # noqa: BLE001
            logger.error(f"process_zero_lease evening report failed for {biz.get('id')}: {e}")
        # Напоминания на порогах 24ч / 12ч / 3ч. Каждый порог отправляется один раз;
        # уже отправленные пороги храним в массиве zero_lease_warns.
        try:
            sent = set(int(h) for h in (biz.get("zero_lease_warns") or []))
        except (TypeError, ValueError):
            sent = set()
        hours_left = (exp - now).total_seconds() / 3600.0
        due = [h for h in ZERO_LEASE_WARN_THRESHOLDS if h not in sent and hours_left <= h]
        if not due:
            continue
        # Отправляем только САМЫЙ близкий подходящий порог (наименьший),
        # остальные пройденные пороги помечаем отправленными без дублей.
        threshold = min(due)
        try:
            from core.notify import notify_user
            from core.notif_i18n import user_lang
            user = await _find_owner_user(db, biz)
            if user:
                lang = user_lang(user)
                cost_ton = zero_upgrade_cost_ton(biz)
                have_ton = round(float(user.get("balance_ton", 0) or 0), 4)
                await notify_user(
                    db, user, title=None, message=None,
                    type_key="zero_lease_expiring", priority="high",
                    i18n_key=("zero_lease_expiring_earned" if float(biz.get("lease_bonus_earned") or 0) > 0
                              else "zero_lease_expiring"),
                    i18n_vars={"biz": _biz_name(biz, lang), "hours": threshold,
                               "city": _city(biz.get("lease_bonus_earned"))},
                    # in-app: «Улучшить за X TON» button (NotificationCenter)
                    payload={"kind": "zero_lease_upgrade", "business_id": biz.get("id"),
                             "upgrade_cost_ton": cost_ton, "balance_ton": have_ton,
                             "hours_left": threshold},
                    # Telegram: the same offer as an inline button into the app
                    reply_markup=await _upgrade_button(db, lang, cost_ton),
                )
            await db.businesses.update_one(
                {"id": biz["id"]},
                {"$set": {"zero_lease_warned": True},
                 "$addToSet": {"zero_lease_warns": {"$each": list(due)}}},
            )
            warned += 1
        except Exception as e:
            logger.error(f"process_zero_lease warn failed for {biz.get('id')}: {e}")
    if warned or expired or restored:
        logger.info(f"process_zero_lease: warned={warned}, expired={expired}, restored={restored}")
    return {"warned": warned, "expired": expired, "restored": restored}


async def restore_wrongly_seized_zero_leases(db) -> int:
    """Вернуть в работу бизнесы 0-го уровня, которые были помечены изъятыми/на
    продаже (is_seized/on_sale/status=on_sale/is_active=False), но срок аренды
    ещё не истёк. Снимаем флаги изъятия с бизнеса и с его листинга (сам листинг
    остаётся активным — арендованный бизнес всегда стоит на маркетплейсе)."""
    now = _now()
    restored = 0
    cursor = db.businesses.find({
        "level": 0,
        "is_zero_business": True,
        "is_trial": {"$ne": True},
        "expires_at": {"$ne": None},
        "$or": [
            {"is_seized": True},
            {"on_sale": True},
            {"status": "on_sale"},
            {"is_active": False},
        ],
    })
    async for biz in cursor:
        exp = _parse_iso(biz.get("expires_at"))
        if not exp or exp <= now:
            # Аренда истекла — восстановлением не занимаемся, это сделает expiry.
            continue
        biz_id = biz.get("id")
        await db.businesses.update_one(
            {"id": biz_id},
            {
                "$set": {"is_active": True, "on_sale": False, "status": "active",
                         "work_status": "idle", "work_status_reason": None},
                "$unset": {"is_seized": "", "seizure_reason": "", "seized_at": "",
                           "former_owner": "", "former_level": ""},
            },
        )
        # Снимаем флаги изъятия с авто-листинга (он должен остаться активным).
        await db.land_listings.update_many(
            {"business_id": biz_id},
            {"$unset": {"is_seized": "", "seizure_reason": "",
                        "former_owner_id": "", "former_level": ""}},
        )
        restored += 1
    if restored:
        logger.info(f"restore_wrongly_seized_zero_leases: восстановлено {restored} арендованных бизнесов 0-го уровня")
    return restored


def _city(ton: float) -> str:
    """A bonus amount in $CITY for a notice: «1 234.5»."""
    return f"{round(float(ton or 0) * 1000, 2):,.2f}".replace(",", " ").rstrip("0").rstrip(".")


async def _take_lease_bonus(db, business: dict, user, session) -> float:
    """Inside the expiry transaction: take back the bonus earned on this free business, capped by what the bonus
    balance still holds (spent bonus is gone). Booked in the ledger and the player's history once per business."""
    earned = round(float(business.get("lease_bonus_earned") or 0), 6)
    if not user or not user.get("id"):
        return 0.0
    await db.users.update_one({"id": user["id"]}, {"$unset": {"lease_bonus_open": ""}}, session=session)
    if earned <= 0:
        return 0.0
    op = f"zero_lease_clawback:{business['id']}"
    if await db.transactions.find_one({"_id": op}, {"_id": 1}, session=session):   # already taken once
        return 0.0
    fresh = await db.users.find_one({"id": user["id"]}, {"bonus_balance": 1}, session=session)
    take = round(min(earned, max(0.0, float((fresh or {}).get("bonus_balance") or 0))), 6)
    if take <= 0:
        return 0.0
    res = await db.users.update_one({"id": user["id"], "bonus_balance": {"$gte": take}},
                                    {"$inc": {"bonus_balance": -take}}, session=session)
    if not res.modified_count:          # the balance moved under us: the transaction retries
        raise RuntimeError("zero_lease_bonus_changed")
    import ledger
    await ledger.record(db, "zero_lease_bonus_clawback", take, real=False, user_id=user["id"], ref=business["id"],
                        operation_id=op, session=session, note=f"earned {earned}")
    now = _now().isoformat()
    await db.transactions.insert_one({
        "_id": op, "id": op, "operation_id": op, "user_id": user["id"], "type": "zero_lease_bonus_clawback",
        "tx_type": "zero_lease_bonus_clawback", "amount": -take, "amount_ton": -take,
        "amount_city": -round(take * 1000, 2), "currency": "bonus",
        "business_id": business["id"], "status": "completed",
        "description": "Списан бонус, заработанный на бесплатном бизнесе за время аренды",
        "details": {"business_id": business["id"], "business_type": business.get("business_type"),
                    "earned_ton": earned, "taken_ton": take},
        "created_at": now, "completed_at": now}, session=session)
    return take


async def take_lease_bonus(db, business: dict, user) -> float:
    """The free business left its owner some other way (seized for inactivity, bought by another player): take
    back the bonus earned on it, as at expiry. Joins the caller's transaction or opens its own."""
    from core import wallet
    return await wallet.transact(db, lambda session: _take_lease_bonus(db, business, user, session))


async def release_bonus_orders(db, user) -> int:
    """Before the lease bonus is taken back: bonus frozen in the player's buy orders goes back to the bonus balance,
    so it can't hide from the clawback in a bid that never fills. Each order gives back its own money once."""
    if not user or not user.get("id"):
        return 0
    n = 0
    try:
        import spot_market
        async for o in db.market_orders.find({"user_id": user["id"], "side": "buy", "status": "active",
                                              "escrow_bonus_ton": {"$gt": 0}}, {"_id": 0, "id": 1}):
            await spot_market._close_buy(o["id"], "cancelled")
            n += 1
    except Exception as e:  # noqa: BLE001
        logger.error(f"lease end: bonus buy orders of {user['id']}: {e}")
    return n


async def lease_lost(db, business: dict, owner_key, user) -> float:
    """Every way a free business leaves its owner other than expiry: close the trial bonus and take back the bonus
    earned on the business — one call per exit path, so none of them can forget a half."""
    import zero_business as zb
    await zb.clawback_lease_bonus(db, owner_key, business)
    await release_bonus_orders(db, user)
    taken = await take_lease_bonus(db, business, user)
    as_of = _now()
    data = await _collect_report(db, business, user, as_of)          # read before the goods leave
    cleared = await end_lease_trading(db, user)
    await _send_final_report(db, business, user, taken, as_of, data, cleared)   # the lease is over this way too
    return taken


async def end_lease_trading(db, user) -> dict:
    """Owner's rule (20 Dec 2026): when the free lease ends, the player's positions leave the trade and the goods
    leave the warehouse — resource lots are withdrawn without returning their goods, buy orders are cancelled with
    their frozen money given back, supply contracts the player sells are closed, and every tradeable resource is
    taken off the warehouse (gift boosters `*_tutorial` stay). Not when the player already owns another business:
    its goods cannot be told apart from the lease's."""
    import zero_business as zb
    if not user or not user.get("id"):
        return {}
    ids = [v for v in (user.get("id"), user.get("wallet_address"), user.get("email")) if v]
    if await zb.count_real_businesses(db, ids):
        return {}
    from business_config import RESOURCE_TYPES
    now = _now().isoformat()
    lots = await db.market_listings.update_many(
        {"seller_id": {"$in": ids}, "status": "active", "tutorial": {"$ne": True}},
        {"$set": {"status": "cancelled", "cancelled_at": now, "cancelled_reason": "zero_lease_ended"}})
    orders = 0
    try:
        import spot_market
        async for o in db.market_orders.find({"user_id": user["id"], "side": "buy", "status": "active"},
                                             {"_id": 0, "id": 1}):
            await spot_market._close_buy(o["id"], "cancelled")          # gives the frozen money back
            orders += 1
    except Exception as e:  # noqa: BLE001
        logger.error(f"lease end: buy orders of {user['id']}: {e}")
    contracts = await db.supply_contracts.update_many(
        {"seller_id": {"$in": ids}, "status": {"$in": ["open", "active"]}},
        {"$set": {"status": "cancelled", "cancelled_by": "system", "cancelled_at": now,
                  "cancelled_reason": "zero_lease_ended"}})
    fresh = await db.users.find_one({"id": user["id"]}, {"_id": 0, "resources": 1}) or {}
    gone = {k: v for k, v in (fresh.get("resources") or {}).items()
            if k in RESOURCE_TYPES and not k.endswith("_tutorial") and isinstance(v, (int, float)) and v > 0}
    if gone:
        await db.users.update_one({"id": user["id"]}, {"$unset": {f"resources.{k}": "" for k in gone}})
        await db.transactions.insert_one({
            "id": f"zero_lease_stock:{user['id']}:{now}", "user_id": user["id"], "type": "zero_lease_stock_removed",
            "tx_type": "zero_lease_stock_removed", "amount": 0, "status": "completed", "details": {"resources": gone},
            "description": "Аренда бесплатного бизнеса закончилась: ресурсы списаны со склада, лоты сняты с торговли",
            "created_at": now})
    return {"lots": lots.modified_count, "orders": orders, "contracts": contracts.modified_count,
            "resources": gone}


async def _collect_report(db, business: dict, user, as_of):
    if not user or not user.get("id"):
        return None
    try:
        import lease_report
        return await lease_report.collect(db, business, user, as_of)
    except Exception as e:  # noqa: BLE001
        logger.error(f"lease report numbers for {business.get('id')} failed: {e}")
        return None


async def _send_final_report(db, business: dict, user, taken_ton: float, as_of, data=None, cleared=None) -> bool:
    """The end-of-lease report (lease_report.py), from the business as it was before it left the player."""
    if not user or not user.get("id"):
        return False
    try:
        import lease_report
        from core.notif_i18n import user_lang
        data = data or await lease_report.collect(db, business, user, as_of)
        await lease_report.send(db, user, lease_report.final_doc(business, data, user_lang(user), taken_ton,
                                                                 cleared=cleared))
        return True
    except Exception as e:  # noqa: BLE001
        logger.error(f"lease report for {business.get('id')} failed: {e}")
        return False


async def migrate_practice_kits(db) -> int:
    """Leases taken under the old practice rule kept their starter kit on the business
    (`zero_trial.remaining_inputs`, used only by the removed practice branch): move what is left to the player's
    warehouse once. The field is taken off first, so a kit can never be given twice."""
    moved = 0
    async for b in db.businesses.find({"level": 0, "is_zero_business": True,
                                       "zero_trial.remaining_inputs": {"$exists": True}},
                                      {"_id": 0, "id": 1, "owner": 1, "zero_trial": 1}):
        left = {k: float(v) for k, v in ((b.get("zero_trial") or {}).get("remaining_inputs") or {}).items()
                if isinstance(v, (int, float)) and v > 0}
        got = await db.businesses.update_one(
            {"id": b["id"], "zero_trial.remaining_inputs": {"$exists": True}},
            {"$unset": {"zero_trial.remaining_inputs": "", "zero_trial.practice_output": ""}})
        if got.modified_count and left and b.get("owner"):
            await db.users.update_one({"$or": [{"id": b["owner"]}, {"wallet_address": b["owner"]}]},
                                      {"$inc": {f"resources.{k}": v for k, v in left.items()}})
            moved += 1
    return moved


async def _expire_zero_business(db, biz: dict) -> bool:
    """Remove an expired level-0 business, free its plot, cancel its lots."""
    business_id = biz.get("id")
    owner = biz.get("owner")
    plot_id = biz.get("plot_id")
    from core import wallet
    import zero_business as zb
    user = await _find_owner_user(db, biz)
    taken = {"ton": 0.0}

    async def expire(session):
        # A previous sweep or an upgrade may have won after the job read this row.
        current = await db.businesses.find_one({
            "id": business_id, "owner": owner, "level": 0, "is_zero_business": True,
            "expires_at": biz.get("expires_at"),
        }, session=session)
        if not current:
            return False
        taken["ton"] = await _take_lease_bonus(db, current, user, session)
        await zb.clawback_lease_bonus(db, owner, current, session=session, reason="expired")
        await db.land_listings.delete_many({"business_id": business_id, "is_zero_business": True}, session=session)
        await db.businesses.delete_one({"_id": current["_id"]}, session=session)
        lots = {"owner": owner, "$or": [{"business_id": business_id}, {"business.id": business_id}]}
        if plot_id:
            lots["id"] = plot_id
        if current.get("zero_owned_plot"):
            await db.plots.update_one(lots, {"$set": {"is_empty": True}, "$unset": {
                "business": "", "business_id": "", "listing_id": ""}}, session=session)
        else:
            await db.plots.delete_one(lots, session=session)
        if user:
            pull = {"businesses_owned": business_id}
            if plot_id and not current.get("zero_owned_plot"):
                pull["plots_owned"] = plot_id
            await db.users.update_one({"id": user["id"]}, {"$pull": pull}, session=session)
        return True

    as_of = _parse_iso(biz.get("expires_at")) or _now()
    report = await _collect_report(db, biz, user, as_of)          # read before the goods leave the warehouse
    await release_bonus_orders(db, user)
    if not await wallet.transact(db, expire):
        return False
    cleared = None
    try:
        cleared = await end_lease_trading(db, user)
    except Exception as e:  # noqa: BLE001
        logger.error(f"_expire_zero_business trading cleanup failed for {business_id}: {e}")

    # 5) The former owner gets the end-of-lease report (lease_report.py: what they did, what owning the business
    #    would have brought, the bonus taken back); the short notice only if the report could not be built.
    try:
        from core.notify import notify_user
        from core.notif_i18n import user_lang
        if user and not await _send_final_report(db, biz, user, taken["ton"], as_of, report, cleared):
            lang = user_lang(user)
            await notify_user(
                db, user, title=None, message=None,
                type_key="zero_lease_expired", priority="high",
                i18n_key="zero_lease_expired_bonus" if taken["ton"] else "zero_lease_expired",
                i18n_vars={"biz": _biz_name(biz, lang), "city": _city(taken["ton"])},
            )
    except Exception as e:
        logger.error(f"_expire_zero_business notify failed for {business_id}: {e}")

    logger.info(f"⏳ zero-lease expired: removed business {business_id}, freed plot {plot_id}")
    return True


# ──────────────────────── 48h market-lot expiry job ─────────────────────────

async def process_market_lot_expiry(db) -> dict:
    """Auto-cancel resource lots older than 48h and return resources to seller."""
    now = _now()
    cutoff = now - timedelta(hours=MARKET_LOT_MAX_HOURS)
    returned = 0
    cursor = db.market_listings.find({"status": "active"})
    async for lot in cursor:
        # Skip system / bot / tutorial lots — only real player resource lots expire.
        if lot.get("is_bot") or lot.get("tutorial"):
            continue
        created = _parse_iso(lot.get("created_at"))
        if not created or created > cutoff:
            continue
        rtype = lot.get("resource_type")
        amount = lot.get("amount", 0) or 0
        seller_id = lot.get("seller_id")
        # Return the reserved resources to the seller's warehouse.
        if seller_id and rtype and amount > 0:
            seller = await db.users.find_one(
                {"$or": [{"id": seller_id}, {"email": lot.get("seller_email")},
                         {"wallet_address": seller_id}]}, {"_id": 0},
            )
            if seller:
                filt = {"id": seller_id}
                if not seller.get("id") == seller_id and seller.get("email"):
                    filt = {"email": seller.get("email")}
                await db.users.update_one(
                    {"$or": [{"id": seller_id}, {"email": lot.get("seller_email")},
                             {"wallet_address": seller_id}]},
                    {"$inc": {f"resources.{rtype}": amount}},
                )
        await db.market_listings.update_one(
            {"id": lot["id"]},
            {"$set": {"status": "cancelled", "cancelled_at": now.isoformat(),
                      "cancelled_reason": "expired_48h"}},
        )
        returned += 1
        # Notify the seller (localized "goods returned" tip).
        try:
            from core.notify import notify_user
            from core.notif_i18n import user_lang
            seller_doc = await db.users.find_one(
                {"$or": [{"id": seller_id}, {"email": lot.get("seller_email")},
                         {"wallet_address": seller_id}]}, {"_id": 0},
            )
            if seller_doc:
                lang = user_lang(seller_doc)
                await notify_user(
                    db, seller_doc, title=None, message=None,
                    type_key="market_lot_returned", priority="info",
                    i18n_key="market_lot_returned",
                    i18n_vars={"res": _res_name(rtype, lang), "amount": int(amount)},
                )
        except Exception as e:
            logger.error(f"process_market_lot_expiry notify failed for {lot.get('id')}: {e}")
    if returned:
        logger.info(f"process_market_lot_expiry: returned {returned} lots (>48h)")
    return {"returned": returned}



# ───────────────── Level-0 seller auto-buyback (24h) ─────────────────────────

# process_zero_level_buyback (24h auto-buyback of level-0 lots) was removed —
# the City Market (market_maker.py) buys these lots after 30 minutes instead.
