"""Funded promo codes. Rally/partner programmes are independent products."""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictInt

from core import claims, wallet
from core.money import grams, micros


class PromoCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    code: str = Field(default="", max_length=80)
    amount: Decimal = Field(gt=0, decimal_places=6, max_digits=19)
    max_uses: StrictInt = Field(default=100, gt=0, le=2**31 - 1)
    starts_at: datetime | None = None
    expires_at: datetime | None = None


class PromoFundingRequest(BaseModel):
    confirmed_micro: StrictInt = Field(gt=0, le=2**53 - 1)


def _code(value):
    return wallet.identifier(value.strip().upper(), 80)


def _date(value):
    if value is None:
        return None
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if not isinstance(value, datetime):
            raise ValueError
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(409, "Некорректный срок промокода") from exc


def _terms(promo):
    try:
        unit = micros(promo.get("amount"))
        maximum, used = promo["max_uses"], promo.get("current_uses", 0)
        if not all(isinstance(n, int) and not isinstance(n, bool) for n in (maximum, used)):
            raise ValueError
        if not 0 <= used <= maximum or maximum < 1 or unit < 1 or maximum * unit > 2**53 - 1:
            raise ValueError
        return unit, (maximum - used) * unit
    except (KeyError, ValueError) as exc:
        raise HTTPException(409, "Сумма и лимит промокода требуют сверки") from exc


def _live(promo, *, funding=False):
    if not promo or promo.get("closed_at") or (not funding and not promo.get("is_active")):
        raise HTTPException(404, "Промокод не найден или неактивен")
    if funding and not promo.get("is_active") and promo.get("funding_status") != "draft":
        raise HTTPException(409, "Промокод отключён")
    now = datetime.now(timezone.utc)
    start, end = _date(promo.get("starts_at")), _date(promo.get("expires_at"))
    if (start and not funding and now < start) or (end and now >= end):
        raise HTTPException(409, "Промокод сейчас недоступен")


async def create(db, actor, data):
    name = wallet.identifier(data.name.strip(), 128)
    code = _code(data.code or "".join(name.split()))
    start, end = _date(data.starts_at), _date(data.expires_at)
    if start and end and start >= end:
        raise HTTPException(422, "Некорректный период действия")
    try:
        if micros(float(data.amount)) != micros(data.amount):
            raise ValueError
    except ValueError as exc:
        raise HTTPException(422, "Некорректная сумма промокода") from exc
    inputs = {"code": code, "name": name, "amount": float(data.amount), "max_uses": data.max_uses,
              "starts_at": start.isoformat() if start else None, "expires_at": end.isoformat() if end else None}
    _, budget = _terms(inputs)
    pid = str(uuid4())

    async def create_draft(cmd):
        if await db.promos.find_one({"code": code}, {"_id": 1}, session=cmd.session):
            raise HTTPException(409, "Такой код уже зарегистрирован")
        doc = {**cmd.common, **inputs, "id": pid, "is_active": False, "current_uses": 0,
               "funding_status": "draft", "created_by": actor, "required_micro": budget}
        await db.promos.insert_one(dict(doc), session=cmd.session)
        return doc
    return await wallet.execute(db, wallet.key("promo-create", code), actor, "promo_create",
                                code, inputs, create_draft)


async def list_open(db):
    result = []
    async for p in db.promos.find({"closed_at": None}, {"_id": 0}).sort("created_at", -1):
        try:
            p["required_micro"] = _terms(p)[1] if not p.get("reserve_id") else 0
        except HTTPException:
            p["required_micro"] = None
        result.append(p)
    return {"promos": result}


async def fund(db, actor, pid, confirmed_micro):
    """The logged-in finance admin opts in to spend their own available real."""
    async def apply(cmd):
        promo = await db.promos.find_one({"id": pid}, session=cmd.session)
        _live(promo, funding=True)
        amount, budget = _terms(promo)
        if promo.get("reserve_id") or not budget or budget != confirmed_micro:
            raise HTTPException(409, "Проверьте сумму резерва и обновите список")
        recorded = await db.promo_uses.count_documents({"promo_id": pid}, session=cmd.session)
        archived = await db.promo_uses_archive.count_documents({"promo_id": pid}, session=cmd.session)
        if recorded + archived != promo.get("current_uses", 0):
            raise HTTPException(409, "История активаций требует сверки")
        reserve_id = await claims.reserve(cmd, "promo:" + pid, wallet.user(actor), "real", budget)
        result = await db.promos.update_one(
            {"_id": promo["_id"], "reserve_id": None, "closed_at": None},
            {"$set": {"funding_status": "funded", "reserve_id": reserve_id, "funded_by": actor,
                      "is_active": True, "funded_micro": budget, "amount_micro": amount,
                      "updated_at": wallet.utc(), "required_micro": 0,
                      "current_uses": promo.get("current_uses", 0)}}, session=cmd.session)
        if not result.matched_count:
            raise HTTPException(409, "Состояние промокода изменилось")
        await _history(cmd, actor, "promo_funding", -float(grams(budget)), promo)
        return {"status": "funded", "promo_id": pid, "reserved_micro": budget, "operation_id": cmd.id}

    return await wallet.execute(db, wallet.key("promo-fund", pid), actor, "promo_fund", pid,
                                {"confirmed_micro": confirmed_micro}, apply)


async def _history(cmd, uid, kind, amount, promo):
    await cmd.db.transactions.insert_one({
        **cmd.common, "id": cmd.id, "operation_id": cmd.id, "user_id": uid, "type": kind, "amount": amount,
        "details": {"promo_id": promo["id"], "promo_code": promo["code"], "promo_name": promo["name"]},
    }, session=cmd.session)


async def close(db, actor, pid):
    async def apply(cmd):
        promo = await db.promos.find_one({"id": pid}, session=cmd.session)
        if not promo or promo.get("closed_at"):
            raise HTTPException(404, "Промокод не найден")
        refund = 0
        if promo.get("reserve_id"):
            remaining = _terms(promo)[1]
            if remaining:
                released = await claims.settle(cmd, promo["reserve_id"])
                refund = released["amount"]
                if micros(refund) != remaining:
                    raise HTTPException(409, "Резерв промокода требует сверки")
                await _history(cmd, promo["funded_by"], "promo_refund", refund, promo)
        result = await db.promos.update_one(
            {"_id": promo["_id"], "closed_at": None},
            {"$set": {"closed_at": wallet.utc(), "closed_by": actor, "is_active": False,
                      "updated_at": wallet.utc(), "funding_status": "closed"}}, session=cmd.session)
        if not result.matched_count:
            raise HTTPException(409, "Состояние промокода изменилось")
        return {"status": "closed", "promo_id": pid, "refunded": refund, "operation_id": cmd.id}
    return await wallet.execute(db, wallet.key("promo-close", pid), actor, "promo_close", pid, {}, apply)


async def activate(db, uid, code):
    normalized = _code(code)
    pid_doc = await db.promos.find_one({"code": normalized}, {"id": 1})
    if not pid_doc:
        raise HTTPException(404, "Промокод не найден или неактивен")
    pid = wallet.identifier(pid_doc.get("id"))
    oid = wallet.key("promo-use", pid, uid)

    async def redeem(cmd):
        promo = await db.promos.find_one({"id": pid, "code": normalized}, session=cmd.session)
        _live(promo)
        unit, remaining = _terms(promo)
        if not promo.get("reserve_id") or promo.get("funding_status") != "funded" or unit != promo.get("amount_micro"):
            raise HTTPException(409, "Промокод ожидает подтверждения бюджета")
        if not remaining:
            raise HTTPException(409, "Лимит промокода исчерпан")
        player = await db.users.find_one({"id": uid}, {"is_banned": 1, "is_blocked": 1}, session=cmd.session)
        if not player or player.get("is_banned") or player.get("is_blocked"):
            raise HTTPException(403, "Промокод недоступен для этого аккаунта")
        if promo.get("eligible_user_ids") is not None and uid not in promo["eligible_user_ids"]:
            raise HTTPException(403, "Промокод недоступен для этого аккаунта")
        amount = float(grams(unit))
        await claims.claim(cmd, db.promo_uses, {"promo_id": pid, "user_id": uid},
                           amount=amount, amount_micro=unit, used_at=cmd.common["created_at"])
        success = await db.promos.update_one(
            {"_id": promo["_id"], "is_active": True, "closed_at": None,
             "reserve_id": promo["reserve_id"], "current_uses": {"$lt": promo["max_uses"]}},
            {"$inc": {"current_uses": 1}, "$set": {"updated_at": wallet.utc()}}, session=cmd.session)
        if not success.matched_count:
            raise HTTPException(409, "Лимит промокода исчерпан")
        payment = await claims.settle(cmd, promo["reserve_id"], [(wallet.user(uid), unit)])
        if payment["remaining_micro"] != remaining - unit:
            raise HTTPException(409, "Резерв промокода требует сверки")
        await _history(cmd, uid, "promo_activation", amount, promo)
        row = await db.users.find_one({"id": uid}, {"balance_ton": 1}, session=cmd.session)
        return {"status": "activated", "operation_id": oid, "amount": amount,
                "promo_name": promo["name"], "new_balance": row["balance_ton"]}
    return await wallet.execute(db, oid, uid, "promo_activation", pid, {"code": normalized}, redeem)

