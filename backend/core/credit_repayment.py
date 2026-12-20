"""
Per-transaction credit repayment.

Whenever a seller receives funds from a sale (resource market or land/business
market), this module withholds the borrower's configured
`salary_deduction_percent` and applies it to all of their active credits.

Rules implemented here:
  * Each active credit takes `gross_amount * salary_deduction_percent` from the
    seller's just-received income (capped to the credit's remaining debt).
  * If the lender is a private bank, the deducted amount is credited to the
    lender's balance.
  * Each deduction is recorded as a `credit_payment` transaction so it shows up
    in the user's history with full context.
  * Returns a summary that callers can attach to API responses so the frontend
    can warn the user "X% of this sale will go to credit repayment".

The functions are deliberately defensive: if anything goes wrong we log and
return zero so a credit-system bug never blocks the actual sale.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)


async def get_active_credits(db, seller_id: str, seller_wallet: str | None = None) -> List[Dict[str, Any]]:
    """Return all active/overdue credits owned by the given borrower."""
    if not seller_id and not seller_wallet:
        return []
    or_clauses = []
    if seller_id:
        or_clauses.append({"borrower_id": seller_id})
    if seller_wallet:
        or_clauses.append({"borrower_wallet": seller_wallet})
    query = {
        "$or": or_clauses,
        "status": {"$in": ["active", "overdue"]},
        "remaining": {"$gt": 0},
    }
    return await db.credits.find(query, {"_id": 0}).to_list(50)


async def estimate_credit_deduction(
    db,
    seller_id: str,
    gross_amount: float,
    seller_wallet: str | None = None,
) -> Dict[str, Any]:
    """
    Pure read: how much of `gross_amount` would be redirected to credit
    repayments if the seller closed a sale right now. No DB writes.
    """
    try:
        if gross_amount <= 0:
            return {"has_credit": False, "total_deduction": 0.0, "credits": []}
        credits = await get_active_credits(db, seller_id, seller_wallet)
        if not credits:
            return {"has_credit": False, "total_deduction": 0.0, "credits": []}
        per_credit = []
        total = 0.0
        for credit in credits:
            pct = float(credit.get("salary_deduction_percent") or 0)
            if credit.get("is_doubled_rate"):
                pct *= 2
            remaining = float(credit.get("remaining") or 0)
            if pct <= 0 or remaining <= 0:
                continue
            raw = gross_amount * pct
            payment = round(min(raw, remaining), 6)
            if payment <= 0:
                continue
            total += payment
            per_credit.append({
                "credit_id": credit.get("id"),
                "lender_name": credit.get("lender_name") or "",
                "lender_type": credit.get("lender_type") or "government",
                "deduction_percent": round(pct * 100, 2),
                "amount": payment,
                "remaining_after": round(max(0.0, remaining - payment), 4),
            })
        return {
            "has_credit": bool(per_credit),
            "total_deduction": round(total, 6),
            "credits": per_credit,
        }
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("estimate_credit_deduction failed: %s", exc)
        return {"has_credit": False, "total_deduction": 0.0, "credits": []}


async def apply_credit_deduction(
    db,
    seller_id: str,
    gross_amount: float,
    *,
    seller_wallet: str | None = None,
    source: str = "sale",
    context: Dict[str, Any] | None = None,
) -> Tuple[float, List[Dict[str, Any]]]:
    """
    Apply credit deductions to the seller for one sale.

    * `gross_amount` is the amount the seller just received (post-tax).
    * Deducts each active credit's `salary_deduction_percent * gross_amount`
      (capped to its remaining debt) from the seller's balance.
    * Credits the deducted amount to the lender's balance (for bank credits).
    * Inserts a `credit_payment` transaction for every credit.

    Returns: (total_deducted_amount, [list of per-credit results]).
    """
    if gross_amount <= 0:
        return 0.0, []

    try:
        credits = await get_active_credits(db, seller_id, seller_wallet)
        if not credits:
            return 0.0, []

        now_iso = datetime.now(timezone.utc).isoformat()
        results: List[Dict[str, Any]] = []
        total_deducted = 0.0

        for credit in credits:
            pct = float(credit.get("salary_deduction_percent") or 0)
            if credit.get("is_doubled_rate"):
                pct *= 2
            remaining = float(credit.get("remaining") or 0)
            if pct <= 0 or remaining <= 0:
                continue

            raw = gross_amount * pct
            payment = round(min(raw, remaining, gross_amount - total_deducted), 6)
            if payment <= 0.0001:
                continue

            # 1) Debit the borrower (seller)
            if credit.get("contract_version") == 2:
                from core.loan_funding import collect
                if credit["borrower_id"] != seller_id and not (
                        seller_wallet and seller_wallet == credit.get("borrower_wallet")):
                    continue
                receipt = await collect(db,credit,payment,now_iso,source)
                total_deducted += payment
                results.append({"credit_id":credit["id"], "amount":payment,
                    "lender_name":credit["lender_name"], "lender_type":credit["lender_type"],
                    "deduction_percent":round(pct*100,2),"remaining_after":receipt["remaining"],
                    "fully_paid":receipt["status"]=="paid"})
                continue

            borrower_filter_or = []
            if credit.get("borrower_id"):
                borrower_filter_or.append({"id": credit["borrower_id"]})
            if credit.get("borrower_wallet"):
                borrower_filter_or.append({"wallet_address": credit["borrower_wallet"]})
            if not borrower_filter_or:
                continue
            from core.balance import debit_user_split
            charge = await debit_user_split(db, {"$or": borrower_filter_or}, payment, use_bonus=False)
            if not charge["ok"]:
                continue

            # 2) Update the credit document
            new_remaining = round(remaining - payment, 6)
            new_paid = round(float(credit.get("paid") or 0) + payment, 6)
            update_set: Dict[str, Any] = {
                "remaining": max(0.0, new_remaining),
                "paid": new_paid,
                "last_payment": now_iso,
            }
            if new_remaining <= 0:
                update_set["status"] = "paid"
                update_set["remaining"] = 0
                update_set["is_doubled_rate"] = False
                update_set["overdue_since"] = None
            else:
                from core.seizure import credit_payment_clears_overdue
                update_set.update(credit_payment_clears_overdue(credit, new_remaining))
            await db.credits.update_one({"id": credit["id"]}, {"$set": update_set})

            # 3) Split payment: interest goes to the bank, principal is a sink
            #    (goes to the government — i.e. nobody is credited). The rule is
            #    "pay interest first, then principal".
            #
            #    interest_total = original principal × interest_rate
            #    interest_remaining = max(0, interest_total - interest_paid_so_far)
            #    interest_part = min(interest_remaining, payment)
            #    principal_part = payment - interest_part
            #
            #    For government credits both parts are sink (legacy behaviour).
            interest_total = round(
                float(credit.get("amount") or 0) * float(credit.get("interest_rate") or 0),
                6,
            )
            # paid BEFORE this payment was applied
            interest_paid_so_far = float(credit.get("paid") or 0)
            interest_remaining = max(0.0, interest_total - interest_paid_so_far)
            interest_part = round(min(interest_remaining, payment), 6)
            # principal_part = payment - interest_part (intentionally not stored — sink)

            if credit.get("lender_type") == "bank" and credit.get("lender_id") and interest_part > 0:
                await db.users.update_one(
                    {"$or": [
                        {"id": credit["lender_id"]},
                        {"wallet_address": credit["lender_id"]},
                    ]},
                    {"$inc": {"balance_ton": interest_part}},
                )

            # platform ledger: the payment returns to the platform, minus the interest a player-owned bank gets
            _bank_part = interest_part if (credit.get("lender_type") == "bank" and credit.get("lender_id")) else 0.0
            try:
                import ledger as _ledger
                await _ledger.record(db, "credit_repaid", payment - _bank_part, user_id=credit.get("borrower_id"), ref=credit.get("id"),
                                     operation_id=str(uuid.uuid4()), note="удержание с продажи")
            except Exception:
                from core import atomic
                if atomic.active():
                    raise
            # 4) History entry — visible in /api/history/transactions
            tx_doc = {
                "id": str(uuid.uuid4()),
                "user_id": credit.get("borrower_id") or "",
                "type": "credit_payment",
                "tx_type": "credit_payment",
                "amount": -payment,
                "amount_ton": payment,
                "status": "completed",
                "created_at": now_iso,
                "credit_id": credit.get("id"),
                "lender_name": credit.get("lender_name") or "",
                "lender_type": credit.get("lender_type") or "government",
                "details": {
                    "lender_type": credit.get("lender_type"),
                    "lender_name": credit.get("lender_name") or "",
                    "credit_remaining_after": max(0.0, new_remaining),
                },
            }
            await db.transactions.insert_one(tx_doc)

            total_deducted += payment
            results.append({
                "credit_id": credit.get("id"),
                "lender_name": credit.get("lender_name") or "",
                "lender_type": credit.get("lender_type") or "government",
                "deduction_percent": round(pct * 100, 2),
                "amount": payment,
                "remaining_after": max(0.0, new_remaining),
                "fully_paid": new_remaining <= 0,
            })

            logger.info(
                "credit_payment: credit=%s borrower=%s -%s GRAM (source=%s)",
                str(credit.get("id"))[:8],
                str(seller_id)[:8],
                round(payment, 4),
                source,
            )

        return round(total_deducted, 6), results
    except Exception as exc:  # pragma: no cover - defensive
        from core import atomic
        if atomic.active():
            raise
        logger.exception("apply_credit_deduction failed: %s", exc)
        return 0.0, []


async def daily_charge(db, cid, uid, requested, now):
    """Bank receives only accrued interest. A daily worker retry cannot charge twice."""
    from core import atomic, balance
    from core.money import credit
    import ledger
    day = now.date().isoformat()

    async def apply(store):
        loan = await store.credits.find_one({"id": cid, "status": {"$in": ["active", "overdue"]},
                                             "charged_day": {"$ne": day}})
        if not loan or (loan.get("borrower_id") and loan["borrower_id"] != uid):
            return 0
        amount = float(credit(min(loan["remaining"], requested)))
        if loan.get("contract_version") == 2:
            from core.loan_funding import collect
            await collect(store,loan,amount,now.isoformat(),"daily",day=day)
            return amount
        charge = await balance.debit_user_split(store, {"id": uid}, amount, use_bonus=False)
        if not charge["ok"]:
            return 0
        left = round(loan["remaining"] - amount, 6)
        changes = {"charged_day": day, "remaining": left, "last_payment": now.isoformat(),
                   "status": "paid" if left == 0 else "active", "is_doubled_rate": False, "overdue_since": None}
        await store.credits.update_one({"_id":loan["_id"]}, {"$inc":{"paid":amount}, "$set": changes})
        interest = 0
        lender = loan.get("lender_id")
        if lender and loan.get("lender_type") == "bank":
            owed = (loan.get("amount") or 0) * (loan.get("interest_rate") or 0) - (loan.get("paid") or 0)
            interest = round(max(0, min(amount, owed)), 6)
            if interest:
                result = await store.users.update_one({"$or":[{"id":lender},{"wallet_address":lender}]},
                                                      {"$inc":{"balance_ton":interest}})
                if not result.matched_count:
                    raise ValueError("missing_lender")
        payment_id = str(uuid.uuid4())
        await ledger.record(store, "credit_repaid", amount-interest, user_id=uid, ref=cid, operation_id=payment_id)
        await store.transactions.insert_one({"id": payment_id, "tx_type":"credit_payment",
            "type":"credit_payment", "user_id":uid, "credit_id":cid, "amount_ton":-amount,
            "bank_interest":interest, "status":"completed", "created_at":now.isoformat()})
        return amount
    from fastapi import HTTPException
    try:
        return await atomic.run(db, apply)
    except HTTPException as exc:
        if exc.detail == "insufficient_available_balance":
            return 0
        raise
