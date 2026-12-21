"""GRAM City background jobs.

The production entry point delegates to core.production_tick. The minute
writer owns inventory, production carry, wear and the period summary. Market
prices stay fixed. Taxes and maintenance in snapshots are reference values.
"""
import asyncio
import logging
import uuid
from datetime import datetime, timezone, timedelta
from core.dtutils import to_aware
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import UpdateOne
import os
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent / '.env')

from business_config import BUSINESSES, TIER_TAXES, MAINTENANCE_COSTS, get_production, get_consumption

# Resource name translations for notifications
RESOURCE_NAMES = {
    "energy": "Энергия", "cu": "Вычисления", "quartz": "Кварц", 
    "traffic": "Трафик", "cooling": "Охлаждение", "biomass": "Биомасса", "scrap": "Металлолом",
    "chips": "Микросхемы", "nft": "NFT-арт", "neurocode": "Нейрокод",
    "logistics": "Топливо", "repair_kits": "Ремкомплект", "vr_experience": "VR-опыт",
    "profit_ton": "Кибер-фуд",
    "neuro_core": "Нейро-ядро", "gold_bill": "Золотой вексель", "license_token": "Лицензия",
    "luck_chip": "Фишка удачи", "war_protocol": "Боевой протокол", 
    "bio_module": "Био-модуль", "gateway_code": "Код шлюза",
}

logger = logging.getLogger(__name__)

# Telegram Bot API base (override via TELEGRAM_API_BASE to route through a proxy).
TELEGRAM_API_BASE = os.environ.get(
    "TELEGRAM_API_BASE", "https://api.telegram.org"
).rstrip("/")


# MongoDB connection
mongo_url = os.environ.get('MONGO_URL', 'mongodb://localhost:27017')
db_name = os.environ.get('DB_NAME', 'ton_city')

# ── Shared MongoDB client for ALL background jobs ─────────────────────────
# Previously every scheduled job created its OWN `AsyncIOMotorClient` on each
# invocation. With ~11 jobs (some running every minute) that produced a
# continuous stream of new connection pools — the driver's pool cleanup and
# GC lag caused thousands of open connections to accumulate on the mongod
# server. On restart the leaking process still held them open while the new
# process opened another full set, which is enough to knock over a modest
# MongoDB instance (or hit the 'too many open files' ulimit).
#
# We now keep exactly ONE shared client per Python process. All jobs read
# `_get_shared_db()` and every previous `client.close()` inside a job is now
# a no-op (the pool lives for the whole process lifetime).
_shared_client: AsyncIOMotorClient | None = None
_shared_db = None


def _get_shared_db():
    """Return the process-wide shared Motor database, creating the client once."""
    global _shared_client, _shared_db
    if _shared_client is None:
        _shared_client = AsyncIOMotorClient(
            mongo_url,
            maxPoolSize=100,
            minPoolSize=5,
            maxIdleTimeMS=60000,
            waitQueueTimeoutMS=10000,
            serverSelectionTimeoutMS=10000,
            connectTimeoutMS=10000,
            retryWrites=True,
        )
        _shared_db = _shared_client[db_name]
    return _shared_db


def _close_shared_client():
    """Close the shared background-tasks client on interpreter shutdown."""
    global _shared_client, _shared_db
    if _shared_client is not None:
        try:
            _shared_client.close()
        except Exception:
            pass
        _shared_client = None
        _shared_db = None


import atexit
atexit.register(_close_shared_client)

# Global scheduler
scheduler: AsyncIOScheduler = None

# Import telegram notifications
try:
    from telegram_notifications import (
        notify_low_durability, notify_critical_durability, notify_business_stopped,
        notify_resources_full, get_user_telegram_chat_id, should_notify, clear_notification_state,
        notify_durability_warning_20,
        RESOURCE_NOTIFICATION_THRESHOLD
    )
    TELEGRAM_ENABLED = True
except ImportError:
    TELEGRAM_ENABLED = False
    logger.warning("Telegram notifications not available")

# Alliance notifications (in-app + telegram bridge, 8 langs)
try:
    from alliance_notifications import send_alliance_notification
except ImportError:
    async def send_alliance_notification(*args, **kwargs):  # noqa: D401
        return None


def get_durability_multiplier(durability: float) -> float:
    """
    Get production multiplier based on durability.
    50-100%: 100% production
    5-50%: 80% production
    0%: 0% production (stopped)
    """
    if durability <= 0:
        return 0.0
    elif durability < 50:
        return 0.8
    else:
        return 1.0


# The shift rule lives in core/business_rules.py (one copy for the whole game).
from core.business_rules import shift_is_active  # noqa: E402,F401  (re-exported)



async def _ensure_economic_tick_indexes(db) -> None:
    """Preserve existing unique indexes and continue if one legacy index conflicts."""
    specs = {
        "businesses": [[("id", 1)], [("owner", 1)], [("owner", 1), ("id", 1)], [("paused_reason", 1)]],
        "users": [[(key, 1)] for key in ("id", "email", "wallet_address", "email_bidx", "wallet_address_bidx")],
        "contracts": [[("vassal_business_id", 1), ("status", 1)], [("id", 1)]],
        "notifications": [[("user_id", 1), ("type", 1), ("telegram_sent", 1)], [("type", 1), ("created_at", 1)]],
        "market_listings": [[("seller_id", 1), ("status", 1)], [("seller_email", 1), ("status", 1)]],
        "supply_contracts": [[("status", 1), ("id", 1)]],
        "tender_contracts": [[("buyer_id", 1), ("status", 1)]],
        "production_retries": [[("period_id", 1), ("status", 1)]],
        "resource_transactions": [[("user_id", 1), ("period_id", 1)]],
    }
    for name, indexes in specs.items():
        coll = db[name]
        try:
            existing = {tuple(i["key"].items()) async for i in coll.list_indexes()}
        except Exception:
            existing = set()
        for fields in indexes:
            if tuple(fields) in existing:
                continue
            try:
                await coll.create_index(fields)
            except Exception:
                logger.warning("Economic tick index unavailable: %s %s", name, fields, exc_info=True)


# ==================== MAIN ECONOMIC TICK ====================

async def economic_tick(*, now=None, dry_run=False):
    """One idempotent UTC minute. A dry run performs no economic writes."""
    from core import production_tick
    from core.pii_crypto import EncryptedDatabase, cipher_from_env

    db = _get_shared_db()
    if not isinstance(db, EncryptedDatabase):
        cipher = cipher_from_env()
        if cipher:
            db = EncryptedDatabase(db, cipher)
    if dry_run:
        return await production_tick.preview(db, now=now)
    result = await production_tick.run_tick(db, now=now)
    if result["status"] != "completed" or not TELEGRAM_ENABLED:
        return result

    # Notifications are dispatched only after the owner transactions commit.
    async def _send_low_resource_tg_batch():
        try:
            pending_notifs = await db.notifications.find(
                {"type": "low_resource", "telegram_sent": {"$ne": True}},
                {"_id": 0}
            ).sort("created_at", 1).to_list(200)

            _public_base = os.environ.get("PUBLIC_APP_URL", "https://gramcity.games").rstrip("/")
            _app_url = f"{_public_base}/trading"

            user_notifs: dict = {}
            for n in pending_notifs:
                uid = n.get("user_id", "")
                if uid not in user_notifs:
                    user_notifs[uid] = []
                user_notifs[uid].append(n)

            for uid, notifs in user_notifs.items():
                chat_id = await get_user_telegram_chat_id(db, uid)
                if not chat_id:
                    # Still mark them so we don't keep scanning forever
                    _mark_ops = [UpdateOne({"id": n["id"]}, {"$set": {"telegram_sent": True}}) for n in notifs]
                    if _mark_ops:
                        try:
                            await db.notifications.bulk_write(_mark_ops, ordered=False)
                        except Exception:
                            pass
                    continue

                user_doc = await db.users.find_one(
                    {"$or": [{"id": uid}, {"wallet_address": uid}]},
                    {"_id": 0, "language": 1},
                )
                ulang = ((user_doc or {}).get("language") or "en").lower()
                from core.notif_i18n import label as _lbl, norm_lang as _nl
                ulang = _nl(ulang)
                heading = _lbl("low_res_heading", ulang)
                btn_text = _lbl("buy_resources", ulang)
                lines = [heading]
                for n in notifs:
                    lines.append(f"• {n.get('message', '')}")
                lines.append(_lbl("low_res_footer", ulang))
                try:
                    from telegram_bot import get_telegram_bot
                    tg_bot = get_telegram_bot()
                    if tg_bot:
                        keyboard = {"inline_keyboard": [[{"text": btn_text, "url": _app_url}]]}
                        await tg_bot.send_message(chat_id, "\n".join(lines), reply_markup=keyboard)
                        _mark_ops = [UpdateOne({"id": n["id"]}, {"$set": {"telegram_sent": True}}) for n in notifs]
                        if _mark_ops:
                            try:
                                await db.notifications.bulk_write(_mark_ops, ordered=False)
                            except Exception:
                                pass
                except Exception as tg_err:
                    logger.debug(f"TG notification failed: {tg_err}")
        except Exception as e:
            logger.debug(f"TG notifications batch: {e}")

    try:
        asyncio.create_task(_send_low_resource_tg_batch())
    except Exception:
        pass
    return result


# ==================== MIDNIGHT DECAY ====================

async def midnight_decay():
    """
    Apply 10% decay to all inventories at 00:00 MSK (21:00 UTC).
    Stimulates daily sales and market activity.
    """
    try:
        logger.info("🌙 === MIDNIGHT DECAY STARTED ===")
        
        db = _get_shared_db()
        
        # The resource decay moved to warehouse_spoilage.py (one daily rule at 21:00 MSK: −10 % of the goods that fit
        # the warehouse, −20 % of the overflow, at least 1 unit). The rest of the midnight work stays here.

        # === TECH UMBRELLA DAILY RENT (frozen on contract, default 100 $CITY/day) ===
        try:
            tech_contracts = await db.contracts.find({"type": "tech_umbrella", "status": "active"}).to_list(100)
            rent_processed = 0
            ct_meta_umbrella = {"icon": "🛡️", "name_ru": "Технологический Зонтик"}
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            for tc in tech_contracts:
                vassal_id = tc.get("vassal_id")
                patron_id = tc.get("patron_id")
                if not vassal_id or not patron_id:
                    continue
                rent_city = float(tc.get("daily_rent_city", 100))  # fix #8: frozen rate
                rent_ton = rent_city / 1000.0

                from core.balance import debit_user_split
                from core import atomic
                async def collect_rent(store):
                    claimed = await store.contracts.update_one(
                        {"id": tc["id"], "status": "active", "rent_paid_day": {"$ne": today_str}},
                        {"$set": {"rent_paid_day": today_str}, "$inc": {"total_patron_income": rent_city}})
                    if not claimed.modified_count:
                        return None
                    paid = await debit_user_split(store, {"$or": [{"id": vassal_id}, {"wallet_address": vassal_id}]},
                                                rent_ton, use_bonus=False)
                    if not paid["ok"]:
                        raise InsufficientRent()
                    received = await store.users.update_one(
                        {"$or": [{"id": patron_id}, {"wallet_address": patron_id}]},
                        {"$inc": {"balance_ton": paid["from_real"]}})
                    if not received.matched_count:
                        raise ValueError("patron_missing")
                    return True

                class InsufficientRent(Exception):
                    pass

                try:
                    charged = await atomic.run(db, collect_rent)
                except InsufficientRent:
                    charged = False
                if charged is None:
                    continue
                if charged:
                    # Tx-history for both sides (Tech Umbrella rent)
                    try:
                        import uuid as _uuid
                        now_iso = datetime.now(timezone.utc).isoformat()
                        patron_username = tc.get("patron_username") or ""
                        vassal_username = tc.get("vassal_username") or ""
                        base = {
                            "contract_id": tc["id"],
                            "contract_type": "tech_umbrella",
                            "rent_city": rent_city,
                            "created_at": now_iso,
                        }
                        await db.transactions.insert_one({
                            **base,
                            "id": str(_uuid.uuid4()),
                            "user_id": vassal_id,
                            "type": "contract_payment_out",
                            "tx_type": "contract_payment_out",
                            "amount_ton": -rent_ton,
                            "counterparty_id": patron_id,
                            "counterparty_username": patron_username,
                            "description": f"Технологический Зонтик: −{rent_city} $CITY → {patron_username or 'patron'}",
                        })
                        await db.transactions.insert_one({
                            **base,
                            "id": str(_uuid.uuid4()),
                            "user_id": patron_id,
                            "type": "contract_payment_in",
                            "tx_type": "contract_payment_in",
                            "amount_ton": rent_ton,
                            "counterparty_id": vassal_id,
                            "counterparty_username": vassal_username,
                            "description": f"Технологический Зонтик: +{rent_city} $CITY от {vassal_username or 'vassal'}",
                        })
                    except Exception as _tx_e:
                        logger.warning(f"tech_umbrella tx-history failed: {_tx_e}")
                    rent_processed += 1
                else:
                    # Violation - can't pay rent (fix #7: notify + auto-cancel on streak)
                    v_days = list(tc.get("violation_days", []))
                    if today_str in v_days:
                        continue
                    v_days.append(today_str)
                    recent = sorted(v_days)[-3:]
                    auto_cancel = False
                    if len(recent) >= 3:
                        from datetime import date as _date
                        try:
                            parsed = [_date.fromisoformat(d) for d in recent]
                            if all((parsed[i + 1] - parsed[i]).days <= 1 for i in range(len(parsed) - 1)):
                                auto_cancel = True
                        except Exception:
                            pass

                    if auto_cancel:
                        await db.contracts.update_one(
                            {"id": tc["id"]},
                            {"$set": {"status": "cancelled", "cancelled_by": "system",
                                      "cancelled_at": datetime.now(timezone.utc).isoformat(),
                                      "violation_days": v_days,
                                      "auto_cancel_reason": "rent_unpaid"}}
                        )
                        if tc.get("vassal_business_id"):
                            await db.businesses.update_one(
                                {"id": tc["vassal_business_id"]},
                                {"$unset": {"contract_buff": "", "contract_id": ""}}
                            )
                        try:
                            vassal_doc = await db.users.find_one(
                                {"$or": [{"id": vassal_id}, {"wallet_address": vassal_id}]},
                                {"_id": 0, "username": 1},
                            )
                            vassal_name = (vassal_doc or {}).get("username") or "?"
                            await send_alliance_notification(
                                db, patron_id, "alliance_auto_cancelled_patron",
                                {"contract_icon": ct_meta_umbrella["icon"],
                                 "contract_name": ct_meta_umbrella["name_ru"],
                                 "vassal_name": vassal_name},
                                extra_fields={"contract_id": tc["id"]},
                            )
                            await send_alliance_notification(
                                db, vassal_id, "alliance_auto_cancelled_vassal",
                                {"contract_icon": ct_meta_umbrella["icon"],
                                 "contract_name": ct_meta_umbrella["name_ru"]},
                                extra_fields={"contract_id": tc["id"]},
                            )
                        except Exception as _e:
                            logger.warning(f"tech umbrella auto-cancel notif failed: {_e}")
                    else:
                        await db.contracts.update_one(
                            {"id": tc["id"]},
                            {"$set": {"violation_days": v_days}}
                        )
                        try:
                            await send_alliance_notification(
                                db, vassal_id, "alliance_violation_vassal",
                                {"contract_icon": ct_meta_umbrella["icon"],
                                 "contract_name": ct_meta_umbrella["name_ru"],
                                 "streak": len(recent),
                                 "reason_key": "_reason_insufficient_rent"},
                                extra_fields={"contract_id": tc["id"]},
                            )
                        except Exception as _e:
                            logger.warning(f"tech umbrella violation notif failed: {_e}")

            if rent_processed > 0:
                logger.info(f"🛡️ Tech Umbrella rent: {rent_processed} contracts processed")
        except Exception as e:
            logger.error(f"❌ Tech Umbrella rent error: {e}")
        
        # (shared client — no per-job close)
        pass
        
    except Exception as e:
        logger.error(f"❌ MIDNIGHT DECAY FAILED: {e}")


# ==================== DURABILITY WEAR ====================

async def apply_global_durability_wear():
    """Compatibility entry point. Production owns the only durability writer."""
    return {"status": "disabled", "handled_by": "economic_tick"}


# ==================== BACKWARD COMPATIBLE FUNCTIONS ====================

async def calculate_business_income(business_type: str, level: int, connections: int) -> dict:
    """Backward compatible income calculation using new data"""
    production = get_production(business_type, level)
    consumption = get_consumption(business_type, level)
    config = BUSINESSES.get(business_type, {})
    tier = config.get("tier", 1)
    
    connection_mult = 1 + connections * 0.1
    
    # Base market price for the produced resource
    produces = config.get("produces", "")
    from business_config import RESOURCE_TYPES as RT
    base_price = RT.get(produces, {}).get("base_price", 0.01)
    
    gross_value = production * base_price * connection_mult
    tax_rate = TIER_TAXES.get(tier, 0.15)
    maintenance = MAINTENANCE_COSTS.get(tier, {}).get(level, 0.05)
    
    net = gross_value * (1 - tax_rate) - maintenance
    
    return {
        "gross": round(gross_value, 4),
        "operating_cost": round(maintenance, 4),
        "tax": round(gross_value * tax_rate, 4),
        "net": round(net, 4),
    }


async def auto_collect_income():
    """Run the full economic tick (backward compatible wrapper)"""
    await economic_tick()


# ==================== SCHEDULER ====================

# ==================== CREDIT PROCESSING ====================

async def process_credits():
    """
    Daily credit processing:
    1. Deduct salary percentage from income for active credits
    2. Detect overdue credits (no payment in specified days)
    3. Double rate for overdue credits
    4. Seize businesses after 7 days of non-payment
    """
    try:
        db = _get_shared_db()
        
        now = datetime.now(timezone.utc)
        active_credits = db.credits.find({"status":{"$in":["active","overdue"]}}, {"_id":0}).sort("_id",1)
        async for credit in active_credits:
            try:
                credit_id = credit["id"]
                borrower_id = credit.get("borrower_id", "")
                borrower_wallet = credit.get("borrower_wallet", "")
                remaining = credit.get("remaining", 0)
                deduction_pct = credit.get("salary_deduction_percent", 0.10)
            
                if remaining <= 0:
                    await db.credits.update_one({"id": credit_id}, {"$set": {"status": "paid", "remaining": 0}})
                    continue
            
                # Find borrower
                identity = {"id": borrower_id} if borrower_id else {"wallet_address": borrower_wallet}
                if not any(identity.values()):
                    continue
                borrower = await db.users.find_one(
                    identity,
                    {"_id": 0}
                )
                if not borrower:
                    continue
            
                # Calculate daily payment from income
                balance = borrower.get("balance_ton", 0)
                daily_income = borrower.get("total_income", 0) / max(1, (now - (to_aware(borrower.get("created_at")) or now)).days or 1)
            
                # Calculate payment amount
                payment = round(daily_income * deduction_pct, 4)
            
                # If overdue and doubled rate active, double the payment
                if credit.get("is_doubled_rate"):
                    payment *= 2
            
                # Limit payment to available balance and remaining debt
                payment = min(payment, balance, remaining)
            
                if payment > 0.0001:
                    from core.credit_repayment import daily_charge
                    payment = await daily_charge(db, credit_id, borrower["id"], payment, now)
                    if payment and credit.get("contract_version") != 2:
                        continue

                # Check overdue status
                fresh = await db.credits.find_one({"id":credit_id, "status":{"$in":["active","overdue"]}})
                if not fresh:
                    continue
                field = "last_qualifying_payment" if fresh.get("contract_version") == 2 else "last_payment"
                last = to_aware(fresh.get(field) or fresh.get("created_at"))
                if (fresh["status"] == "active" and last and
                        (now-last).days >= fresh.get("overdue_penalty_days",3)):
                    changed = await db.credits.update_one({"_id":fresh["_id"], "status":"active",
                        field:fresh.get(field), "remaining":fresh["remaining"]}, {"$set":{
                        "status":"overdue","is_doubled_rate":True, "overdue_since":now.isoformat(), "cure_paid":0}})
                    if not changed.modified_count:
                        continue
                    logger.warning(f"  ⚠️ Credit {credit_id[:8]}: OVERDUE - doubled rate activated")
                
                    # Send notification
                    from core.notify import notify_user as _nu
                    await _nu(db, borrower_id, title="Кредит просрочен",
                              message=f"Кредит просрочен! Ставка удвоена. Погасите долг {remaining:.2f} GRAM.",
                              type_key="credit_overdue", priority="warning",
                              i18n_key="credit_overdue", i18n_vars={"remaining": f"{remaining:.2f}"})
            
                # Seize the collateral: overdue for 7 days with nothing paid since (core.seizure.credit_in_default).
                # Same path as the daily seizure sweep — GRAM CITY lists the business, the credit keeps its debt
                # and the sale repays it first (the old inline branch handed the business to «government»
                # and wrote the debt off).
                try:
                    from core.seizure import credit_in_default, seize_credit_collateral
                    fresh = await db.credits.find_one({"id": credit_id}, {"_id": 0})
                    if fresh and credit_in_default(fresh, now):
                        listing = await seize_credit_collateral(db, fresh)
                        if listing:
                            logger.warning(f"  🏛️ Credit {credit_id[:8]}: collateral seized, listed at {listing.get('price')} GRAM")
                            try:
                                await db.transactions.insert_one({
                                    "id": str(uuid.uuid4()), "user_id": borrower_id,
                                    "type": "business_seized", "tx_type": "business_seized",
                                    "amount": 0, "amount_ton": 0, "status": "completed",
                                    "created_at": now.isoformat(), "credit_id": credit_id,
                                    "details": {"lender_type": credit.get("lender_type"), "lender_name": credit.get("lender_name"),
                                                "business_id": credit.get("collateral_business_id"),
                                                "business_type": credit.get("collateral_business_type"),
                                                "remaining_debt": fresh.get("remaining", 0)},
                                })
                            except Exception as _seize_e:
                                logger.warning(f"seize tx insert failed: {_seize_e}")
                except Exception as _se:
                    logger.error(f"credit seizure failed for {credit_id}: {_se}")
            except Exception:
                logger.exception("Credit processing failed for %s", credit.get("id"))
        logger.info("✅ Credit processing complete")
        # (shared client — no per-job close)
        pass
        
    except Exception as e:
        logger.error(f"❌ Credit processing error: {e}")


# ==================== WAREHOUSE SPOILAGE ====================

SPOILAGE_BATCH = 500
# only the fields the spoilage needs (core.warehouse: owner keys, alliance storage bonus) — not whole user documents
SPOILAGE_PROJECTION = {"_id": 0, "id": 1, "username": 1, "resources": 1, "alliance_effects": 1, "city_pass_storage": 1,
                       "wallet_address": 1, "email": 1}


async def _spoilage_candidates(db, batch: int = SPOILAGE_BATCH):
    """Players with a non-empty warehouse only, in batches by id (ТЗ M19): bounded memory, no full documents."""
    flt = {"resources": {"$type": "object", "$ne": {}}}
    last = ""
    while True:
        q = {**flt, "id": {"$type": "string", "$gt": last}}
        rows = await db.users.find(q, SPOILAGE_PROJECTION).sort("id", 1).limit(batch).to_list(batch)
        for row in rows:
            yield row
        if len(rows) < batch:
            return
        last = rows[-1]["id"]


async def process_warehouse_spoilage():
    """
    Daily warehouse spoilage:
    If user's total warehouse usage exceeds capacity,
    50% of the overflow is destroyed each day.
    """
    try:
        db = _get_shared_db()
        
        now = datetime.now(timezone.utc)
        
        # EVERY player (it used to stop at the first 1 000); capacity by the ONE warehouse rule of the game
        # (core/warehouse.py, storage buffs included — they used to be ignored). Only the goods IN the warehouse
        # spoil and are counted here: resources put up on the market are not punished.
        from core import warehouse as _whr
        spoiled_count = 0

        async for user in _spoilage_candidates(db):
            uid = user.get("id", "")
            if not uid:
                continue
            businesses = await _whr.user_businesses(db, user)
            if not businesses:
                continue
            total_capacity = _whr.total_capacity(businesses, await _whr.buff_map_for(db, businesses), user)
            total_used = _whr.used_by_resources(user.get("resources"))
            user_resources = user.get("resources", {}) or {}
            res_items = []  # [(resource, weighted_amount, raw_amount)]
            for resource, amount in user_resources.items():
                try:
                    raw = int(float(amount))
                except (TypeError, ValueError):
                    continue
                if raw > 0:
                    res_items.append((resource, raw * get_warehouse_weight(resource), raw))

            overflow = total_used - total_capacity
            if overflow <= 0:
                continue

            # 50% of the (weighted) overflow is destroyed.
            spoilage = int(overflow * 0.5)
            if spoilage <= 0:
                continue

            # Distribute spoilage proportionally across the user's resources,
            # destroying from the canonical user.resources store. `spoilage` is in
            # weighted units, so convert back to raw units per resource by weight.
            remaining_spoil = spoilage
            for resource, weighted_amt, raw_amt in sorted(res_items, key=lambda x: -x[1]):
                if remaining_spoil <= 0:
                    break
                w = get_warehouse_weight(resource) or 1
                destroy_raw = min(raw_amt, max(1, int(remaining_spoil / w)))
                if destroy_raw <= 0:
                    continue
                # guarded: a sale / production that took the goods meanwhile never drives the stock below zero
                done = await db.users.update_one(
                    {"id": uid, f"resources.{resource}": {"$gte": destroy_raw}},
                    {"$inc": {f"resources.{resource}": -destroy_raw}}
                )
                if not done.modified_count:
                    continue
                remaining_spoil -= destroy_raw * w

            spoiled_count += 1
            logger.info(f"  🗑️ User {user.get('username', uid[:8])}: spoiled {spoilage} units (used {total_used}/{total_capacity})")

            # Notify user
            from core.notify import notify_user as _nu
            await _nu(db, uid, title="Склад переполнен",
                      message=f"Склад переполнен! Испорчено {spoilage} единиц товара.",
                      type_key="warehouse_spoilage", priority="warning",
                      i18n_key="warehouse_spoilage", i18n_vars={"spoilage": spoilage})
        
        logger.info(f"✅ Warehouse spoilage: {spoiled_count} users affected")
        # (shared client — no per-job close)
        pass
    except Exception as e:
        logger.error(f"❌ Warehouse spoilage error: {e}")



# ==================== NOTIFICATIONS SENDER ====================

async def send_pending_notifications():
    """Send pending notifications via Telegram (generic sender).
    
    i18n: message wrapper (heading and inline home button) is rendered in
    the user's preferred language (`users.language`, ru/en supported —
    everything else falls back to en). The per-notification `title` and
    `message` fields are sent verbatim — callers are expected to have
    stored them already localised (see `notify_user` in core/notify.py).
    """
    try:
        db = _get_shared_db()
        
        # Unified flag: `telegram_sent`. `low_resource` is excluded because
        # the dedicated `_send_low_resource_tg_batch` sender inside
        # `economic_tick` composes a consolidated message with an inline
        # "💎 Купить ресурсы / Buy resources" keyboard. Both senders now
        # use the same `telegram_sent` field for dedup; the type filter
        # here is defence-in-depth against ordering races between the two.
        notifications = await db.notifications.find(
            {
                "read": False,
                "telegram_sent": {"$ne": True},
                "type": {"$ne": "low_resource"},
            },
            {"_id": 0}
        ).sort("created_at", -1).to_list(100)
        
        if not notifications:
            return
        
        bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        if not bot_token:
            return

        # i18n: labels for the generic sender. Sub-keys are keyed by user
        # language; unknown languages fall back to English. Extend here to
        # add more locales in the future.
        _I18N = {
            "en": {
                "brand_line": "🏙️ <b>GRAM City</b>",
                "home_button": "🏠 Main menu",
            },
            "ru": {
                "brand_line": "🏙️ <b>GRAM City</b>",
                "home_button": "🏠 На главную",
            },
        }
        
        import aiohttp
        
        async with aiohttp.ClientSession() as session:
            for notif in notifications:
                user_id = notif.get("user_id", "")
                user = await db.users.find_one(
                    {"$or": [{"id": user_id}, {"wallet_address": user_id}]},
                    {"_id": 0}
                )
                if not user:
                    continue

                # Resolve Telegram chat_id: prefer the user's own
                # `telegram_chat_id`; only fall back to the username→chat
                # mapping when the modern field is missing. Skipping users
                # who have neither.
                chat_id = user.get("telegram_chat_id")
                if not chat_id and user.get("telegram_username"):
                    tg_mapping = await db.telegram_mappings.find_one(
                        {"username": user.get("telegram_username")},
                        {"_id": 0}
                    )
                    chat_id = (tg_mapping or {}).get("chat_id")
                if not chat_id:
                    continue

                # Language pick (ru/en, default en). Same rule as
                # _send_low_resource_tg_batch above.
                from core.notif_i18n import norm_lang as _nl2, label as _lbl2
                ulang = _nl2(user.get("language"))
                labels = {"brand_line": "🏙️ <b>GRAM City</b>", "home_button": _lbl2("home_button", ulang)}

                title_txt = notif.get("title") or ""
                body_txt = notif.get("message", "")
                # Layout: brand line → bold title → body. `title` is only
                # included when present so old-style notifications (body
                # only) still render cleanly.
                parts = [labels["brand_line"]]
                if title_txt:
                    parts.append(f"<b>{title_txt}</b>")
                parts.append(body_txt)
                message = "\n\n".join(p for p in parts if p)

                reply_markup = {
                    "inline_keyboard": [
                        [{"text": labels["home_button"], "callback_data": "back_to_menu"}]
                    ]
                }

                try:
                    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
                    await session.post(url, json={
                        "chat_id": chat_id,
                        "text": message,
                        "parse_mode": "HTML",
                        "reply_markup": reply_markup,
                    })
                    
                    await db.notifications.update_one(
                        {"user_id": user_id, "created_at": notif["created_at"]},
                        {"$set": {"telegram_sent": True}}
                    )
                except Exception as e:
                    logger.error(f"Telegram send error: {e}")
        
    except Exception as e:
        logger.error(f"❌ Notification sender error: {e}")


async def send_withdrawal_unlock_notifications():
    """Send Telegram notifications when withdrawal lock expires"""
    try:
        db = _get_shared_db()
        
        now = datetime.now(timezone.utc)
        
        # Find scheduled notifications that are due and not sent
        scheduled = await db.scheduled_notifications.find({
            "type": "withdrawal_unlocked",
            "sent": False,
            "scheduled_at": {"$lte": now.isoformat()}
        }).to_list(100)
        
        if not scheduled:
            # (shared client — no per-job close)
            pass
            return
        
        bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        if not bot_token:
            logger.warning("TELEGRAM_BOT_TOKEN not set, skipping withdrawal unlock notifications")
            # (shared client — no per-job close)
            pass
            return
        
        import aiohttp
        
        async with aiohttp.ClientSession() as session:
            for notif in scheduled:
                user_id = notif.get("user_id")
                user = await db.users.find_one(
                    {"$or": [{"id": user_id}, {"wallet_address": user_id}]},
                    {"_id": 0}
                )
                
                if not user:
                    await db.scheduled_notifications.update_one(
                        {"_id": notif.get("_id")},
                        {"$set": {"sent": True, "error": "user_not_found"}}
                    )
                    continue
                
                # Get telegram chat_id
                tg_username = user.get("telegram_username")
                if not tg_username:
                    await db.scheduled_notifications.update_one(
                        {"_id": notif.get("_id")},
                        {"$set": {"sent": True, "error": "no_telegram"}}
                    )
                    continue
                
                tg_mapping = await db.telegram_mappings.find_one(
                    {"username": tg_username},
                    {"_id": 0}
                )
                
                if not tg_mapping or not tg_mapping.get("chat_id"):
                    await db.scheduled_notifications.update_one(
                        {"_id": notif.get("_id")},
                        {"$set": {"sent": True, "error": "no_chat_id"}}
                    )
                    continue
                
                chat_id = tg_mapping["chat_id"]
                message = "🔓 <b>Вывод средств разблокирован!</b>\n\nБлокировка после изменения настроек 2FA снята. Теперь вы можете выводить средства."
                
                try:
                    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
                    resp = await session.post(url, json={
                        "chat_id": chat_id,
                        "text": message,
                        "parse_mode": "HTML"
                    })
                    
                    await db.scheduled_notifications.update_one(
                        {"_id": notif.get("_id")},
                        {"$set": {"sent": True, "sent_at": now.isoformat()}}
                    )
                    
                    logger.info(f"✅ Withdrawal unlock notification sent to user {user_id}")
                    
                except Exception as e:
                    logger.error(f"Failed to send withdrawal unlock notification: {e}")
                    await db.scheduled_notifications.update_one(
                        {"_id": notif.get("_id")},
                        {"$set": {"error": str(e)}}
                    )
        
        # (shared client — no per-job close)
        pass
        
    except Exception as e:
        logger.error(f"❌ Withdrawal unlock notification error: {e}")


# ==================== ALLIANCE CONTRACT EXPIRATION ====================

async def expire_alliance_contracts():
    """
    Mark alliance contracts (collection: `contracts`) as 'expired' once
    their `expires_at` has passed, and strip `contract_buff`/`contract_id`
    (and `patron_id` if this contract created the patron linkage) from
    the vassal's business so buffs stop taking effect immediately.
    """
    try:
        db = _get_shared_db()
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        # Active contracts whose expires_at has passed
        due = await db.contracts.find(
            {"status": "active", "expires_at": {"$lte": now_iso}},
            {"_id": 0},
        ).to_list(length=None)

        expired_count = 0
        for c in due:
            # Mark as expired
            await db.contracts.update_one(
                {"id": c["id"]},
                {"$set": {"status": "expired", "expires_at_actual": now_iso}},
            )
            # Detach contract_buff/contract_id from the vassal's business.
            # NOTE: patron_id stays — patron relationship has its own 7-day cooldown rule
            # and is not automatically dissolved when the alliance contract ends.
            vbid = c.get("vassal_business_id")
            if vbid:
                await db.businesses.update_one(
                    {"id": vbid, "contract_id": c["id"]},
                    {"$unset": {"contract_buff": "", "contract_id": ""}},
                )
            expired_count += 1

        if expired_count:
            logger.info(f"⏳ Alliance contracts expired: {expired_count}")

        # (shared client — no per-job close)
        pass
    except Exception as e:
        logger.error(f"❌ expire_alliance_contracts error: {e}")


async def publish_scheduled_announcements():
    """Publish announcements whose scheduled_at time has arrived — one at a time, under the same database lock as
    a manual «Отправить» (server._broadcast_lock_take), so two fan-outs never overlap, whatever process runs them."""
    try:                                                   # auto-translations of announcements live one day
        import announcement_i18n as _ai18n
        await _ai18n.cleanup(_get_shared_db())
    except Exception:
        pass
    try:
        import server as _srv
        if getattr(_srv, "_broadcast_active", False):
            return                                   # a fan-out is running here: retry on the next tick
        db = _get_shared_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        due = await db.announcements.find(
            {"status": "scheduled", "scheduled_at": {"$lte": now_iso}}, {"_id": 0}
        ).sort("scheduled_at", 1).to_list(20)
        for ann in due:
            if not await _srv._broadcast_lock_take(ann["id"]):
                return                               # another broadcast is running (maybe in another process)
            # Atomically claim so we don't double-publish on overlapping runs.
            claimed = await db.announcements.update_one(
                {"id": ann["id"], "status": "scheduled"},
                {"$set": {"status": "published", "published_at": datetime.now(timezone.utc).isoformat(),
                          "delivery": {"status": "starting", "started_at": datetime.now(timezone.utc).isoformat()}}},
            )
            if claimed.modified_count == 0:
                await _srv._broadcast_lock_release(ann["id"])
                continue
            await _srv._run_announcement_guarded(ann)   # frees the lock when done
            logger.info(f"Published scheduled announcement: {ann.get('title')}")
    except Exception as e:
        logger.error(f"publish_scheduled_announcements error: {e}")


async def auto_complete_expired_tutorials_job():
    """Auto-finish tutorials idle for >20 min (grants a random T3 on the
    user's FIRST completion only). See routes.tutorial for the core logic."""
    try:
        db = _get_shared_db()
        from routes.tutorial import auto_complete_expired_tutorials
        n = await auto_complete_expired_tutorials(db, timeout_minutes=20)
        if n:
            logger.info(f"⏱️ Auto-completed {n} expired tutorial(s)")
    except Exception as e:
        logger.error(f"auto_complete_expired_tutorials_job error: {e}")


async def seize_inactive_businesses_job():
    """Ежедневно изымает бизнесы у неактивных на рынке пользователей."""
    try:
        _db = _get_shared_db()
        from inactivity import seize_inactive_businesses
        res = await seize_inactive_businesses(_db)
        logger.info(f"🏛️ Inactivity seizure job: {res}")
    except Exception as e:
        logger.error(f"seize_inactive_businesses_job error: {e}")


async def smart_price_watch_job():
    try:
        import smart_notify as _sn
        if _sn._DB is None:
            _sn.init(_get_shared_db())
        res = await _sn.price_watch()
        if res.get("alerts"):
            logger.info(f"📈 smart price alerts: {res}")
    except Exception as e:
        logger.warning(f"smart_price_watch_job failed: {e}")


async def smart_queue_flush_job():
    try:
        import smart_notify as _sn
        if _sn._DB is None:
            _sn.init(_get_shared_db())
        res = await _sn.flush_queue()
        if res.get("sent") or res.get("dropped"):
            logger.info(f"🌙 smart quiet-hours queue: {res}")
    except Exception as e:
        logger.warning(f"smart_queue_flush_job failed: {e}")


def init_scheduler():
    """Initialize APScheduler with all background tasks"""
    global scheduler
    
    # one run at a time per job, missed runs are merged into one (no overlap, no burst)
    scheduler = AsyncIOScheduler(job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 60})
    # Main economic tick - every minute.
    # coalesce=True → if we fell behind for any reason (long DB latency, host
    #   pause, deploy), collapse the missed runs into a single one instead of
    #   trying to catch up N ticks in a row.
    # max_instances=1 → default, but explicit for clarity.
    # misfire_grace_time=30 → APScheduler still fires the tick even if it
    #   arrives up to 30 s late, but never queues additional ones behind it.
    scheduler.add_job(
        economic_tick,
        trigger=IntervalTrigger(minutes=1),
        id="economic_tick",
        name="Economic Tick (Every Minute)",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=30,
    )
    
    # Smart notifications: market price watch (hourly) + quiet-hours Telegram queue (every 10 min)
    scheduler.add_job(
        smart_price_watch_job,
        trigger=IntervalTrigger(hours=1),
        id="smart_price_watch",
        name="Smart notifications: market price watch (hourly)",
        replace_existing=True, coalesce=True, max_instances=1,
    )
    scheduler.add_job(
        smart_queue_flush_job,
        trigger=IntervalTrigger(minutes=10),
        id="smart_queue_flush",
        name="Smart notifications: deliver after quiet hours",
        replace_existing=True, coalesce=True, max_instances=1,
    )

    # Midnight decay - daily at 21:00 UTC (00:00 MSK)
    scheduler.add_job(
        midnight_decay,
        trigger=CronTrigger(hour=21, minute=0),
        id="midnight_decay",
        name="Midnight Decay (00:00 MSK)",
        replace_existing=True,
    )

    # Daily seizure of inactive users' businesses (market activity check).
    scheduler.add_job(
        seize_inactive_businesses_job,
        trigger=CronTrigger(hour=22, minute=30),
        id="seize_inactive_businesses",
        name="Seize inactive users' businesses (daily)",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )

    # Forced seizure sweep - daily at 21:15 UTC. Seizes businesses that sat at 0%
    # durability for 7 days and collateral of defaulted credits (GRAM CITY resale).
    async def _seizure_job():
        try:
            from core.seizure import process_seizures
            await process_seizures(_get_shared_db())
        except Exception as e:
            logger.error(f"seizure job failed: {e}")
    scheduler.add_job(
        _seizure_job,
        trigger=CronTrigger(hour=21, minute=15),
        id="forced_seizure_sweep",
        name="Forced Seizure Sweep (daily)",
        replace_existing=True,
    )

    # Level-0 (test) business 3-day lease — every 10 min: warn 12h before expiry,
    # remove the business + free the plot at expiry, cancel its market lots.
    async def _zero_lease_job():
        try:
            from zero_lease import process_zero_lease
            await process_zero_lease(_get_shared_db())
        except Exception as e:
            logger.error(f"zero-lease job failed: {e}")
    scheduler.add_job(
        _zero_lease_job,
        trigger=IntervalTrigger(minutes=10),
        id="zero_lease_sweep",
        name="Level-0 lease sweep (every 10 min)",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )

    # Market resource lots that sit unsold for 48h — every 15 min: auto-cancel
    # and return the resources to the seller with a localized tip.
    async def _market_lot_expiry_job():
        try:
            from zero_lease import process_market_lot_expiry
            await process_market_lot_expiry(_get_shared_db())
        except Exception as e:
            logger.error(f"market-lot expiry job failed: {e}")
    scheduler.add_job(
        _market_lot_expiry_job,
        trigger=IntervalTrigger(minutes=15),
        id="market_lot_expiry",
        name="Market lot 48h expiry (every 15 min)",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )

    # (The old 24h auto-buyback of level-0 lots was removed: the City Market
    #  buys them after 30 minutes, with tax, limits and a journal — market_maker.py.)

    # Credit processing - daily at 22:00 UTC (01:00 MSK)
    scheduler.add_job(
        process_credits,
        trigger=CronTrigger(hour=22, minute=0),
        id="credit_processing",
        name="Credit Processing Daily",
        replace_existing=True,
    )
    
    # Warehouse spoilage (warehouse_spoilage.py): checked every 5 min, runs once a day at the admin's MSK time (21:00).
    # Replaces the old «−10 % of everything at 00:00» + «−50 % of the overflow at 00:30».
    async def _warehouse_spoilage_tick():
        try:
            import warehouse_spoilage as _ws
            await _ws.run(_get_shared_db())
        except Exception as _wse:
            logger.error(f"❌ Warehouse spoilage error: {_wse}")
    scheduler.add_job(
        _warehouse_spoilage_tick,
        trigger=IntervalTrigger(minutes=5),
        id="warehouse_spoilage",
        name="Warehouse Spoilage Daily (21:00 MSK)",
        replace_existing=True, coalesce=True, max_instances=1,
    )
    
    # Notification sender - every 5 minutes
    scheduler.add_job(
        send_pending_notifications,
        trigger=IntervalTrigger(minutes=5),
        id="notification_sender",
        name="Notification Sender",
        replace_existing=True,
    )
    
    # Withdrawal unlock notifications - every 1 minute (for testing)
    scheduler.add_job(
        send_withdrawal_unlock_notifications,
        trigger=IntervalTrigger(minutes=5),
        id="withdrawal_unlock_notifications",
        name="Withdrawal Unlock Notifications",
        replace_existing=True,
    )
    
    # Auto-withdrawal processor - every 10 minutes
    scheduler.add_job(
        process_auto_withdrawals,
        trigger=IntervalTrigger(minutes=10),
        id="auto_withdrawal_processor",
        name="Auto Withdrawal Processor",
        replace_existing=True,
    )

    # Alliance contract expiration - every minute
    scheduler.add_job(
        expire_alliance_contracts,
        trigger=IntervalTrigger(minutes=5),
        id="alliance_contract_expiration",
        name="Alliance Contract Expiration",
        replace_existing=True,
    )

    # Scheduled announcements publisher - every minute
    scheduler.add_job(
        publish_scheduled_announcements,
        trigger=IntervalTrigger(minutes=1),
        id="scheduled_announcements",
        name="Scheduled Announcements Publisher",
        replace_existing=True,
        coalesce=True,
    )

    # Tutorial auto-complete — every minute; finishes tutorials idle >20 min
    scheduler.add_job(
        auto_complete_expired_tutorials_job,
        trigger=IntervalTrigger(minutes=5),
        id="tutorial_auto_complete",
        name="Tutorial Auto-Complete (20m timeout)",
        replace_existing=True,
        coalesce=True,
    )

    # Tender (B2B) clearing — every 5 minutes (with catch-up logic for missed hours).
    # The previous CronTrigger(minute=0) was fragile: if backend was down or restarted
    # at HH:00 UTC, the entire hourly clearing was missed. Now we run every 5 min and
    # run_tender_clearing() picks up overdue contracts even if their HH:00 was missed.
    try:
        from routes.tenders import run_tender_clearing as _tender_clearing
        scheduler.add_job(
            _tender_clearing,
            trigger=IntervalTrigger(minutes=5),
            id="tender_clearing",
            name="Tender B2B Clearing (every 5 min + catch-up)",
            replace_existing=True,
            misfire_grace_time=3600,  # tolerate up to 1h of scheduler downtime
            coalesce=True,
        )
        logger.info("📅 Tender Clearing: Every 5 minutes (catch-up enabled, misfire_grace=1h)")
    except Exception as _e:
        logger.warning("tender clearing job not registered: %s", _e)

    # ==== Referral Rally promo jobs ====
    try:
        from promo_scheduler import (
            referral_rally_freeze_job, referral_rally_reminder_job,
        )
        # Freeze check — every minute
        scheduler.add_job(
            referral_rally_freeze_job,
            trigger=IntervalTrigger(minutes=1),
            id="referral_rally_freeze",
            name="Referral Rally Freeze Check (every minute)",
            replace_existing=True,
            coalesce=True,
        )
        # Smart reminder push — every 5 minutes.
        # Fires "day_before" (≤24h to end) and "final_hour" (≤60min to end)
        # broadcasts, each at most once per campaign.
        scheduler.add_job(
            referral_rally_reminder_job,
            trigger=IntervalTrigger(minutes=5),
            id="referral_rally_reminder",
            name="Referral Rally Reminder Push (24h & final-hour)",
            replace_existing=True,
            misfire_grace_time=600,
            coalesce=True,
        )
        # NOTE: the automatic daily 10:00 MSK broadcast was removed — the promo
        # broadcast is now triggered MANUALLY by the admin via the "Разослать"
        # button in the promo panel (POST /api/admin/promo/referral-rally/broadcast).
        logger.info("📅 Referral Rally: freeze/minute + reminder push every 5 min")
    except Exception as _e:
        logger.warning("referral rally jobs not registered: %s", _e)
    
    # Daily user-ideas digest — every day at 07:00 UTC (10:00 MSK).
    # Collects all un-sent ideas into a Russian .txt and sends it as a Telegram
    # document to every admin with a connected Telegram chat.
    async def _ideas_digest_job():
        try:
            from routes.roadmap import send_daily_ideas_digest
            await send_daily_ideas_digest(_get_shared_db())
        except Exception as e:
            logger.error(f"ideas digest job failed: {e}")
    scheduler.add_job(
        _ideas_digest_job,
        trigger=CronTrigger(hour=7, minute=0),
        id="daily_ideas_digest",
        name="Daily User Ideas Digest (10:00 MSK)",
        replace_existing=True,
        misfire_grace_time=3600,
        coalesce=True,
    )
    logger.info("📅 Ideas Digest: Daily at 07:00 UTC (10:00 MSK)")

    logger.info("✅ Scheduler initialized with V2.0 economic engine")
    logger.info("📅 Economic Tick: Every 1 minute")
    logger.info("📅 Midnight Decay: Daily at 21:00 UTC (00:00 MSK)")
    logger.info("📅 Credit Processing: Daily at 22:00 UTC")
    logger.info("📅 Warehouse Spoilage: daily at 21:00 MSK (checked every 5 min)")
    logger.info("📅 Notifications: Every 5 minutes")
    logger.info("📅 Auto Withdrawals: Every 10 minutes")
    
    return scheduler


def start_scheduler():
    """Start the scheduler"""
    global scheduler
    if scheduler is None:
        init_scheduler()
    if not scheduler.running:
        scheduler.start()
        logger.info("🚀 Scheduler started")
        # Ensure economic-tick indexes exist as soon as the leader starts.
        # `bulk_write` filters on {"id": ...} explode without them; the
        # per-collection create_index calls are idempotent and cheap.
        try:
            asyncio.create_task(_ensure_economic_tick_indexes(_get_shared_db()))
        except Exception as _e:
            logger.warning(f"[scheduler] index bootstrap task failed: {_e}")
        # Immediately run a tender clearing pass on startup to catch up on any
        # contracts that became overdue while the backend was offline.
        try:
            from routes.tenders import run_tender_clearing as _tender_clearing
            asyncio.create_task(_tender_clearing())
            logger.info("⚡ Startup tender clearing catch-up scheduled")
        except Exception as _e:
            logger.warning("startup tender catch-up failed: %s", _e)
        # Seized-for-inactivity listings put up at the old 1 TON fallback get a fair price right away.
        try:
            from inactivity import reprice_underpriced_listings as _reprice_seized
            asyncio.create_task(_reprice_seized(_get_shared_db()))
        except Exception as _e:
            logger.warning("startup seized reprice failed: %s", _e)


def shutdown_scheduler():
    """Shutdown the scheduler"""
    global scheduler
    if scheduler and scheduler.running:
        scheduler.shutdown()
        logger.info("🛑 Scheduler stopped")


async def trigger_auto_collection_now():
    """Manually trigger economic tick"""
    logger.info("🔧 Manual economic tick triggered...")
    await economic_tick()


async def process_auto_withdrawals():
    """
    Auto-process withdrawals:
    1. Instant withdrawals: process immediately when pending
    2. Standard withdrawals: auto-approve after 24 hours if admin hasn't acted
    """
    try:
        logger.info("💸 === AUTO WITHDRAWAL PROCESSOR STARTED ===")
        
        db = _get_shared_db()
        
        now = datetime.now(timezone.utc)
        hours_24_ago = now - timedelta(hours=24)
        
        # Get withdrawal wallet mnemonic. F2: mnemonics are stored encrypted
        # (Fernet, prefix `enc::`), so we MUST decrypt before passing to the
        # TON SDK. Without this, `Wallets.from_mnemonics(...)` fails because
        # it receives ciphertext.
        from mnemonic_crypto import decrypt_mnemonic

        withdrawal_wallet = await db.admin_settings.find_one({"type": "withdrawal_wallet"}, {"_id": 0})
        seed = decrypt_mnemonic(withdrawal_wallet.get("mnemonic")) if withdrawal_wallet else None

        if not seed:
            sender_wallet = await db.admin_settings.find_one({"type": "sender_wallet"}, {"_id": 0})
            seed = decrypt_mnemonic(sender_wallet.get("mnemonic")) if sender_wallet else None

        if not seed:
            seed = os.environ.get("TON_WALLET_MNEMONIC")
        
        if not seed:
            logger.warning("💸 No withdrawal wallet configured - skipping auto withdrawals")
            # (shared client — no per-job close)
            pass
            return
        
        # 1. Process instant withdrawals (process immediately)
        instant_pending = await db.transactions.find({
            "tx_type": "instant_withdrawal",
            "status": "pending", "auto_hold": {"$exists": False}
        }, {"_id": 0}).to_list(50)
        
        logger.info(f"💸 Found {len(instant_pending)} instant withdrawals to process")
        
        for tx in instant_pending:
            await process_single_withdrawal(db, tx, seed)
        
        # 2. Process standard withdrawals older than 24 hours
        standard_pending = await db.transactions.find({
            "tx_type": {"$in": ["withdrawal", None]},
            "type": "withdrawal",
            "status": "pending", "auto_hold": {"$exists": False},
            "created_at": {"$lte": hours_24_ago.isoformat()}
        }, {"_id": 0}).to_list(50)
        
        logger.info(f"💸 Found {len(standard_pending)} standard withdrawals older than 24h")
        
        for tx in standard_pending:
            await process_single_withdrawal(db, tx, seed)

        # 3. Founder Pass investors: «instant» (auto_after = request time) and «within 12 h» (auto_after = +12 h)
        prio_pending = await db.transactions.find({
            "tx_type": "withdrawal",
            "status": "pending", "auto_hold": {"$exists": False},
            "auto_after": {"$lte": now.isoformat()},
        }, {"_id": 0}).to_list(50)
        if prio_pending:
            logger.info(f"💸 Found {len(prio_pending)} investor-priority withdrawals due")
        for tx in prio_pending:
            await process_single_withdrawal(db, tx, seed)

        # 4. payouts held for a multi-account check (multi_accounts.py): asked again — the admin may have decided
        #    (a request is held only when an automatic run found it due, so every held one is due)
        held = await db.transactions.find({"status": "pending", "auto_hold": {"$exists": True}}, {"_id": 0}).to_list(50)
        for tx in held:
            await process_single_withdrawal(db, tx, seed)
        
        # (shared client — no per-job close)
        pass
        logger.info("💸 === AUTO WITHDRAWAL PROCESSOR COMPLETED ===")
        
    except Exception as e:
        logger.error(f"❌ Error in auto withdrawal processor: {e}")


async def process_single_withdrawal(db, tx: dict, seed: str):
    """Pay one request out — through withdrawals.approve, the ONE payout implementation (atomic lock, payout to
    the request's own address, no refund when the TON may already have left, refund by account id)."""
    import withdrawals as _wd
    tx_id = tx.get("id")
    try:
        r = await _wd.approve(db, tx_id, seed=seed, auto=True)
        logger.info(f"✅ Auto-withdrawal {tx_id} completed: {r.get('hash')}")
    except _wd.WithdrawalError as e:
        logger.warning(f"💸 Auto-withdrawal {tx_id} not paid: {e.detail}")
    except Exception as e:
        logger.error(f"❌ Error processing withdrawal {tx_id}: {e}")
