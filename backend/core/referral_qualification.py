"""One server-written purchase receipt, one delayed qualification, at most one activation per buyer.

C8: the activation bonus is real money, so it is paid only from funds that exist:
  • the referral pool `pool:referral` (wallet account, funded by the admin/marketing budget) — a wallet posting
    pool → referrer; or
  • the platform's own real revenue from the qualifying purchase (the buyer paid ≥ the bonus in real to the
    platform: a City plot, a buyout, an upgrade; for a resale only the platform's tax counts).
Neither covers the bonus → the referral is still qualified (rally / partner programs count it) but the payout
waits (`payout_pending`) and is retried by process() once the pool is funded. Nothing is printed."""
from datetime import timedelta, timezone
import logging

from core.dtutils import to_aware, utcnow
from core.money import credit, micros
from core.wallet import transact

POOL = "pool:referral"

log = logging.getLogger(__name__)
MINIMUM = 1.5
HOLD = 7


def purchase(payment, channel):
    """Attach the durable job to the actual receipt. No webhook or client-supplied amount."""
    if not payment.get("ok"):
        raise ValueError("payment_required")
    return {"from_real": payment["from_real"], "from_bonus": payment["from_bonus"],
            "status": "completed", "qualification_source": channel, "qualification_state": "new"}


def eligible(tx, minimum):
    if (tx.get("status") != "completed" or not tx.get("user_id") or not tx.get("id")
            or any(tx.get(k) for k in ("refunded", "reversed", "chargeback", "tutorial", "is_trial", "is_zero_business"))
            or tx.get("business_type") == "trial_center"):
        return False
    channel = tx.get("qualification_source")
    if channel in ("city", "island"):
        if tx.get("type") != "land_purchase":
            return False
    elif channel == "resale":
        if tx.get("type") not in ("land_purchase", "business_purchase") or not tx.get("listing_id"):
            return False
    elif channel == "buyout":
        if tx.get("type") != "business_purchase" or not tx.get("business_id"):
            return False
    elif channel == "graduate":
        if tx.get("type") != "business_upgrade" or not (tx.get("details") or {}).get("zero_to_one"):
            return False
    else:
        return False
    try:
        cash, bonus = micros(tx["from_real"]), micros(tx["from_bonus"])
        total = abs(float(tx.get("amount_ton", tx.get("amount"))))
        return cash >= micros(minimum) > 0 and cash + bonus == micros(round(total, 6))
    except (ValueError, KeyError, TypeError, OverflowError):
        return False


async def relationship(db, a, b, *, session=None):
    """Only strong identifiers. Shared IP alone is never a reason to exclude a household."""
    if a["id"] == b["id"]:
        return "self"
    if a.get("wallet_address") and a["wallet_address"] == b.get("wallet_address"):
        return "wallet"
    for field in ("telegram_id", "telegram_chat_id"):
        if a.get(field) and str(a[field]) == str(b.get(field)):
            return "telegram"
    devices = await db.user_devices.distinct("dev", {"user_id": a["id"], "kind": "id"}, session=session)
    if devices:
        common = await db.user_devices.distinct("dev", {"user_id": b["id"], "kind": "id",
                                                        "dev": {"$in": devices}}, session=session)
        if common:
            ignored = await db.user_devices_ignored.distinct("dev", {"dev": {"$in": common}}, session=session)
            if set(common) - set(ignored):
                return "device"
    return None


def referring(user):
    return (user.get("partner_ref_id") or user.get("referrer_id") or user.get("ref_by")
            or user.get("invited_by") or user.get("referrerId"))


async def _receipt_revenue(db, session, tx):
    """Real the platform itself received from this purchase (the seller was the platform or it took a tax)."""
    real = float(tx.get("from_real") or 0)
    if tx.get("qualification_source") != "resale":
        return real
    taxed = 0.0
    async for row in db.platform_ledger.find({"kind": {"$in": ["land_market_tax", "resale_tax", "seized_business"]},
                                              "ref": tx.get("listing_id")}, {"real_ton": 1}, session=session):
        taxed += float(row.get("real_ton") or 0)
    return min(real, taxed)


async def _funding(db, session, tx, bonus):
    from core import wallet
    units = micros(credit(bonus))
    pool = await db.wallet_accounts.find_one({"_id": wallet.key("account", POOL, "real")}, {"available": 1},
                                            session=session)
    if pool and int(pool.get("available") or 0) >= units:
        return "pool"
    if tx and micros(round(await _receipt_revenue(db, session, tx), 6)) >= units:
        return "receipt"
    return None


async def _activate(db, session, event, buyer, now, tx=None):
    import ledger
    from core import wallet
    uid, rid = buyer["id"], event["referrer_id"]
    bonus = event["bonus"]
    if (not bonus or buyer.get("referral_activation_paid")
            or await db.transactions.find_one({"tx_type": "referral_activation_bonus",
                                               "referred_user_id": uid}, session=session)):
        return False
    funding = await _funding(db, session, tx, bonus)
    if not funding:
        event["payout_pending"] = "referral_pool_empty"
        return False
    claimed = await db.users.update_one({"id": uid, "referral_activation_paid": {"$ne": True}},
        {"$set": {"referral_activation_paid": True, "referral_activation_paid_at": now.isoformat()}}, session=session)
    if not claimed.modified_count:
        return False
    key = "referral_activation:" + uid
    if funding == "pool":
        # One balanced wallet posting pool:referral → referrer, in this transaction.
        cmd = wallet.Command(db, session, wallet.key("referral_activation", uid), "system:referral",
                             "referral_activation", uid, now.isoformat())
        await cmd.move("real", POOL, wallet.user(rid), micros(credit(bonus)))
        await db.wallet_ledger.insert_many(cmd.lines, ordered=True, session=session)
        paid = await db.users.update_one({"id": rid}, {"$inc": {"referralBonusEarned": bonus}}, session=session)
    else:
        paid = await db.users.update_one({"id": rid}, {"$inc": {"balance_ton": bonus,
                                          "referralBonusEarned": bonus}}, session=session)
    if not paid.matched_count:
        raise ValueError("missing_referrer")
    stamp = now.isoformat()
    await db.platform_ledger.insert_one({"_id": key, "id": key, "kind": "referral_activation",
        "dir": "out", "ton": bonus, "real_ton": bonus, "asset": "real", "operation_id": key,
        "user_id": rid, "ref": uid, "external": False,
        "breakdown": {"funding": funding, "account": POOL if funding == "pool" else None,
                      "receipt": event["_id"]},
        "day": ledger._day(now), "created_at": stamp, "note": event["_id"]}, session=session)
    await db.transactions.insert_one({"_id": key, "id": key, "type": "referral_activation_bonus",
        "tx_type": "referral_activation_bonus", "user_id": rid, "amount_ton": bonus, "balance": "real",
        "from_address": "system", "to_address": rid, "status": "completed", "campaign_id": event["campaign_id"],
        "referred_user_id": uid, "referred_username": buyer.get("username"), "source_id": event["_id"],
        "funding": funding,
        "description": "Бонус за подтверждённую покупку реферала", "created_at": stamp}, session=session)
    event.pop("payout_pending", None)
    return True


async def retry_pending(db, now=None, limit=200):
    """Pay qualified referrals whose bonus waited for the referral pool (each at most once)."""
    moment = to_aware(now or utcnow()).astimezone(timezone.utc)
    done = 0
    async for row in db.qualified_referrals.find({"paid": False, "payout_pending": {"$exists": True}},
                                                 {"_id": 1}).limit(limit):
        async def work(session, rid=row["_id"]):
            event = await db.qualified_referrals.find_one({"_id": rid, "paid": False}, session=session)
            if not event:
                return False
            buyer = await db.users.find_one({"id": event["user_id"]}, session=session)
            tx = await db.transactions.find_one({"id": rid}, session=session)
            if not buyer:
                return False
            paid = await _activate(db, session, event, buyer, moment, tx)
            if paid:
                await db.qualified_referrals.update_one({"_id": rid}, {"$set": {"paid": True, "paid_at": moment.isoformat()},
                                                                       "$unset": {"payout_pending": ""}}, session=session)
            return paid
        try:
            done += int(bool(await transact(db, work)))
        except Exception:
            log.exception("Pending referral payout failed for %s", row.get("_id"))
    return done


async def evaluate(db, tx_id, now=None):
    moment = to_aware(now or utcnow()).astimezone(timezone.utc)
    stamp = moment.isoformat()

    async def work(session):
        tx = await db.transactions.find_one({"id": tx_id, "qualification_state": {"$in": ["new", "hold"]}},
                                            session=session)
        if not tx:
            return
        async def state(value, **fields):
            # Also lock the source: a concurrent refund forces a transaction retry.
            await db.transactions.update_one({"_id": tx["_id"]}, {"$set": {
                "qualification_state": value, **fields}}, session=session)
        when = to_aware(tx.get("created_at"))
        buyer = await db.users.find_one({"id": tx.get("user_id")}, session=session)
        rid = referring(buyer or {})
        ref = await db.users.find_one({"id": rid}, session=session) if rid else None
        if not buyer or not ref or not when or when > moment or str(rid) == str(buyer["id"]):
            return await state("excluded")
        if tx["qualification_state"] == "new":
            campaign = await db.promo_campaigns.find_one({"type": "referral_rally", "status": "active"}, session=session)
            if campaign and not to_aware(campaign["starts_at"]) <= when < to_aware(campaign["ends_at"]):
                campaign = None
            cfg = (campaign or {}).get("config") or {}
            days = cfg.get("hold_days", HOLD)
            minimum = cfg.get("min_real_ton", MINIMUM)
            bonus = cfg.get("per_active_ton", 1.5) if campaign else 0
            if type(days) is not int or not HOLD <= days <= 14 or micros(minimum) < micros(bonus):
                return await state("review", qualification_reason="invalid_config")
            if not eligible(tx, minimum):
                return await state("excluded")
            until = (when + timedelta(days=days)).astimezone(timezone.utc).isoformat()
            await state("hold", qualification_due=until, qualification_ref=rid,
                        qualification_campaign=(campaign or {}).get("id"), qualification_min=minimum,
                        qualification_bonus=bonus)
            return
        if not eligible(tx, tx["qualification_min"]):
            return await state("cancelled")
        if tx["qualification_due"] > stamp:
            return
        linked = await relationship(db, buyer, ref, session=session)
        if tx.get("qualification_source") == "resale":
            seller = await db.users.find_one({"id": tx.get("to_user_id")}, session=session)
            if not seller or rid == seller["id"] or await relationship(db, buyer, seller, session=session):
                linked = "related_resale"
        if linked or rid != tx["qualification_ref"]:
            return await state("review", qualification_reason=linked or "attribution_changed")
        cid = tx["qualification_campaign"]
        partner = ref.get("b2b_is_partner") or await db.partner_programs.find_one(
            {"referrer_user_id": rid, "active": {"$ne": False}}, session=session)
        if cid:
            # Write to serialize a payout with campaign cancellation or finalization.
            campaign = await db.promo_campaigns.update_one({"id": cid, "status": "active"},
                {"$inc": {"qualified_purchases": 1}}, session=session)
            if not campaign.matched_count:
                cid = None
        event = {"_id": tx_id, "type": "qualified_referral", "user_id": buyer["id"], "referrer_id": rid,
                 "campaign_id": cid, "partner": bool(partner), "created_at": when.astimezone(timezone.utc).isoformat(),
                 "qualified_at": stamp, "real": tx["from_real"], "bonus": tx["qualification_bonus"] if cid and not partner else 0}
        await state("qualified")
        event["paid"] = await _activate(db, session, event, buyer, moment, tx)
        await db.qualified_referrals.insert_one(dict(event), session=session)
        return event
    return await transact(db, work)


async def recheck_review(db, receipt, actor, reason):
    """After an appeal, retry the same eligibility rules. No manual mark-as-paid."""
    from fastapi import HTTPException
    if len(reason.strip()) < 8:
        raise HTTPException(422, "review_reason_required")
    result = await db.transactions.update_one(
        {"id": receipt, "qualification_state": "review", "qualification_due": {"$exists": True},
         "user_id": {"$ne": actor}, "qualification_ref": {"$ne": actor}},
        {"$set": {"qualification_state": "hold"},
         "$push": {"qualification_reviews": {"at": utcnow().isoformat(), "by": actor, "reason": reason.strip()}}})
    if not result.modified_count:
        raise HTTPException(409, "review_unavailable")
    return {"queued": True}


async def process(db, now=None, limit=200):
    moment = to_aware(now or utcnow()).astimezone(timezone.utc)
    for query in ({"qualification_state": "new"},
                  {"qualification_state": "hold", "qualification_due": {"$lte": moment.isoformat()}}):
        async for row in db.transactions.find(query, {"id": 1}).sort("qualification_due", 1).limit(limit):
            try:
                event = await evaluate(db, row["id"], moment)
                if event:
                    from promo_service import invalidate_leaderboard_cache
                    invalidate_leaderboard_cache()
                    from routes.partner_programs import check_partner_conditions
                    await check_partner_conditions(db, event["user_id"])
            except Exception:
                log.exception("Referral evaluation failed for receipt %s", row.get("id"))
    await retry_pending(db, moment, limit)


async def indexes(db):
    await db.transactions.create_index([("qualification_state", 1), ("qualification_due", 1)],
                                       partialFilterExpression={"qualification_state": {"$exists": True}})
    await db.qualified_referrals.create_index([("referrer_id", 1), ("campaign_id", 1), ("user_id", 1)])
    await db.qualified_referrals.create_index([("user_id", 1), ("created_at", 1)])
    await db.qualified_referrals.create_index([("paid", 1), ("payout_pending", 1)],
                                              partialFilterExpression={"payout_pending": {"$exists": True}})
