"""Единая логика списания $CITY/TON: сначала бонусный баланс, затем реальный.

Правило: «Недостаточно средств» — только если бонус + доступный реальный
баланс меньше стоимости. Иначе списываем весь бонус, остаток — с реального.
Расчёт в Decimal, условный find_one_and_update с проверкой резерва.
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from pymongo import ReturnDocument

from core.money import number, credit, debit

logger = logging.getLogger(__name__)
CITY_PER_TON = 1000.0


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def split_amounts(bonus: float, real_available: float, amount: float) -> Dict[str, Any]:
    """Spend whole microGRAMs only. Invalid inputs never become free purchases."""
    failed = {"ok": False, "from_bonus": 0.0, "from_real": 0.0}
    try:
        cost = debit(amount)
        promo = min(credit(bonus), cost)
        cash = cost - promo
        if cash > credit(real_available):
            return failed
    except ValueError:
        return failed
    return {"ok": True, "from_bonus": float(promo), "from_real": float(cash)}


async def debit_user_split(
    db,
    match: dict,
    amount: float,
    *,
    session=None,
    use_bonus: bool = True,
    respect_frozen: bool = True,
    other_hold=0,
    extra_update: dict | None = None,
) -> Dict[str, Any]:
    """Атомарное списание `amount` TON: бонус → реальный.

    Возвращает {ok, from_bonus, from_real, bonus_balance, balance_ton} либо
    {ok: False, reason: 'insufficient'|'user_not_found'|'race', bonus_balance, balance_ton}.
    `extra_update` — дополнительные операторы ($push/$inc) в том же апдейте.
    """
    if not match or any(v is None or v == "" for v in match.values()):
        return {"ok": False, "reason": "user_not_found"}
    try:
        amount = debit(amount)
        other_hold = number(other_hold)
    except ValueError:
        return {"ok": False, "reason": "invalid_amount"}
    # Compatibility parameter retained. No caller can spend pledged funds.
    if not respect_frozen:
        raise ValueError("escrow_required")
    for op, fields in (extra_update or {}).items():
        if op not in ("$inc", "$push") or any(
            key.split(".")[0] in ("bonus_balance", "balance_ton", "frozen_city_for_tenders")
            for key in fields
        ):
            raise ValueError("unsafe_extra_update")
    proj = {"id": 1, "wallet_address": 1, "lease_bonus_open": 1, "bonus_balance": 1, "balance_ton": 1, "frozen_city_for_tenders": 1, "tender_reserved_micro": 1, "tender_reserve_version": 1}
    opts = {'session': session} if session is not None else {}
    for _ in range(8):
        u = await db.users.find_one(match, proj, **opts)
        if not u:
            return {"ok": False, "reason": "user_not_found"}
        try:
            bonus = number(u.get("bonus_balance") or 0) if use_bonus else number(0)
            real = number(u.get("balance_ton") or 0)
            frozen = await locked_real(db, u, session)
        except ValueError:
            logger.error("Invalid wallet or tender hold for user_id=%s", u.get("id"))
            from frozen_tenders import report_inconsistency      # H1: an incident, not extra balance
            await report_inconsistency(db, u.get("id"), "invalid_counter",
                                       frozen_city=u.get("frozen_city_for_tenders"),
                                       reserved_micro=u.get("tender_reserved_micro"))
            return {"ok": False, "reason": "inconsistent_balance"}
        available = max(0, real - frozen - other_hold)
        parts = split_amounts(bonus, available, amount)
        if not parts["ok"]:
            return {"ok": False, "reason": "insufficient", "bonus_balance": float(bonus),
                    "balance_ton": float(real), "available": float(bonus + available)}
        from_bonus, from_real = parts["from_bonus"], parts["from_real"]
        # Re-read on any change to the funding split or tender counter.
        filt = {**match, "_id": u["_id"], "frozen_city_for_tenders": u.get("frozen_city_for_tenders")}
        for key in ("tender_reserved_micro", "tender_reserve_version"):
            filt[key] = u.get(key)
        inc = {}
        if from_bonus:
            filt["bonus_balance"] = {"$eq": u["bonus_balance"], "$gte": from_bonus}
            inc["bonus_balance"] = -from_bonus
        if from_real:
            required = number(from_real) + frozen + other_hold
            filt["balance_ton"] = {"$eq": u["balance_ton"], "$gte": float(required)}
            inc["balance_ton"] = -from_real
        update: dict = {"$inc": inc} if inc else {}
        for k, v in (extra_update or {}).items():
            if k == "$inc":
                update.setdefault("$inc", {}).update(v)
            else:
                update[k] = v
        try:
            res = await db.users.find_one_and_update(
                filt, update, return_document=ReturnDocument.AFTER, projection=proj, **opts,
            )
        except Exception as e:                       # FerretDB (test setups): findAndModify without "fields"
            if session is not None or getattr(e, "code", None) != 238:
                raise
            res = await db.users.find_one_and_update(filt, update, return_document=ReturnDocument.AFTER)
        if res:
            if from_bonus and u.get("lease_bonus_open"):      # only players earning on a free business
                import zero_business
                await zero_business.cap_lease_bonus(db, [u.get("id"), u.get("wallet_address")],
                                                    res.get("bonus_balance"), session=session)
            return {"ok": True, "from_bonus": from_bonus, "from_real": from_real,
                    "bonus_balance": _f(res.get("bonus_balance")), "balance_ton": _f(res.get("balance_ton"))}
    return {"ok": False, "reason": "race"}


async def refund_split(db, match: dict, from_bonus: float, from_real: float) -> None:
    """Откат списания (например, если следующий шаг покупки не удался)."""
    inc = {}
    if _f(from_bonus) > 0:
        inc["bonus_balance"] = _f(from_bonus)
    if _f(from_real) > 0:
        inc["balance_ton"] = _f(from_real)
    if inc:
        await db.users.update_one(match, {"$inc": inc})


def total_available_ton(user_doc: dict, respect_frozen: bool = True) -> float:
    """Бонус + реальный (минус заморозка по контрактам) в TON."""
    if not user_doc:
        return 0.0
    bonus = _f(user_doc.get("bonus_balance"))
    real = _f(user_doc.get("balance_ton"))
    frozen = _f(user_doc.get("frozen_city_for_tenders")) / CITY_PER_TON if respect_frozen else 0.0
    if frozen < 0 or bonus < 0 or real < 0:
        return 0.0
    return bonus + max(0.0, real - frozen)


async def total_available_ton_live(db, user_doc: dict, respect_frozen: bool = True) -> float:
    """total_available_ton, with the frozen escrow taken from the contracts that really hold it
    (a drifted counter — a finished contract that never released its escrow — is healed on the way)."""
    if not user_doc:
        return 0.0
    if respect_frozen and _f(user_doc.get("frozen_city_for_tenders")) > 0:
        try:
            from frozen_tenders import effective_frozen_city
            user_doc = {**user_doc, "frozen_city_for_tenders": await effective_frozen_city(db, user_doc)}
        except Exception:
            pass
    return total_available_ton(user_doc, respect_frozen)


def insufficient_detail(lang: str | None, need_ton: float, have_ton: float) -> dict:
    """Структурированная ошибка «Недостаточно средств» (локализуется фронтом и бэком)."""
    from core.notif_i18n import label
    need_city = round(need_ton * CITY_PER_TON, 2)
    have_city = round(max(0.0, have_ton) * CITY_PER_TON, 2)
    return {
        "code": "insufficient_funds",
        "need_city": need_city,
        "have_city": have_city,
        "message": label("insufficient_funds_detail", lang).format(need=f"{need_city:g}", have=f"{have_city:g}"),
    }


async def locked_real(db, row, session=None):
    """Pending withdrawals, rental and Spot funds have already left balance_ton.
    Tender holds remain in balance_ton and must be excluded even after counter drift.
    """
    from frozen_tenders import actual_reserved, city_to_micro
    stored = city_to_micro(row.get("frozen_city_for_tenders"))
    micro = row.get("tender_reserved_micro", stored)
    if type(micro) is bool or not isinstance(micro, int) or micro < 0:
        raise ValueError("invalid_tender_counter")
    live = await actual_reserved(db, row["id"], session) if row.get("id") else 0
    return number(max(stored, micro, live)) / 1_000_000


async def submit_withdrawal(db, uid, amount, document, other_hold=0):
    """Debit once and create the corresponding pending obligation in the same commit."""
    from core import atomic
    from core.money import micros
    from fastapi import HTTPException

    async def work(store, op):
        from core.loan_funding import outstanding_hold
        user = await store.users.find_one({"id":uid})
        if not user:
            raise HTTPException(404,"player_missing")
        hold = await outstanding_hold(store,user)
        paid = await debit_user_split(store, {"id": uid}, amount, use_bonus=False, other_hold=max(other_hold,hold))
        if not paid["ok"]:
            raise HTTPException(400, "Недостаточно свободных средств")
        await store.transactions.insert_one({**document, "user_id": uid, "operation_id": op,
                                              "reserved_micro": micros(debit(amount))})
        return {"balance_ton": paid["balance_ton"]}
    return await atomic.once(db, "withdraw", uid, document["id"],
                             [amount, document["tx_type"], document.get("to_address")], work)
