"""One funding rule for the order book, resource market and land sales."""
from dataclasses import dataclass

from core.money import credit, number


@dataclass(frozen=True)
class Settlement:
    real: float
    bonus: float
    real_fee: float
    bonus_fee: float
    rounding: str

    @property
    def proceeds(self):
        return round(self.real + self.bonus, 6)

    @property
    def fee(self):
        return round(self.real_fee + self.bonus_fee, 6)

    def increments(self):
        return {k: v for k, v in (("balance_ton", self.real), ("bonus_balance", self.bonus),
                                  ("total_income", self.proceeds)) if v}


def settle(paid, net, *, bonus_only=False):
    """Allocate net proceeds by asset. Keep rounding residuals on the fee side."""
    real, bonus = number(paid["from_real"]), number(paid["from_bonus"])
    total = real + bonus
    if not total:
        raise ValueError("unfunded_sale")
    net = min(total, number(net))
    # Multiply before dividing to avoid losing an exact micro-unit on recurring ratios.
    cash = credit(net * real / total)
    promo = credit(net * bonus / total)
    residual = net - cash - promo
    return Settlement(float(0 if bonus_only else cash), float(promo + (cash if bonus_only else 0)),
                      float(real - cash), float(bonus - promo), str(residual))


def escrow_part(escrow, bonus, cost):
    """Return a funded part or reject. A fill cannot consume more than the order holds."""
    total, promo, need = map(number, (escrow, bonus, cost))
    if not 0 < need <= total or promo > total:
        raise ValueError("insufficient_escrow")
    share = max(need - (total - promo), credit(need * promo / total))
    return {"bonus": float(share), "real": float(need - share)}


async def credit_proceeds(db, match, split, *, session=None):
    """Legacy documents can store explicit null. Never overwrite an existing numeric amount."""
    increments = split.increments()
    user = await db.users.find_one(match, {k: 1 for k in increments}, session=session)
    if not user:
        return False
    for field in increments:
        if field in user and user[field] is None:
            await db.users.update_one({"_id": user["_id"], field: None}, {"$set": {field: 0}}, session=session)
    result = await db.users.update_one({"_id": user["_id"]}, {"$inc": increments}, session=session)
    return bool(result.matched_count)
