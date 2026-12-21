"""One funding rule for the order book, resource market and land sales.

Seller paid in bonus only (`bonus_only`): the seller has no business or a level-0 one (owner's rule,
zero_business.seller_paid_in_bonus). A level 1+ seller is paid in what the buyer paid with, a mixed payment in
the same real/bonus proportion after tax. The real part the buyer paid for a bonus-only seller's net is then
platform money: `Settlement.converted_real` is booked to the City treasury with a wallet
posting and a `bonus_settlement_real` ledger entry (book_converted_real) — it never disappears.
"""
from dataclasses import dataclass

from core.money import credit, grams, micros, number

PLATFORM_ACCOUNT = "treasury:city"


@dataclass(frozen=True)
class Settlement:
    real: float
    bonus: float
    real_fee: float
    bonus_fee: float
    rounding: str
    converted_real: float = 0.0      # buyer's real that the seller received as bonus (bonus_only)

    @property
    def proceeds(self):
        return round(self.real + self.bonus, 6)

    @property
    def fee(self):
        return round(self.real_fee + self.bonus_fee, 6)

    @property
    def paid_to(self):
        """Where the seller's money went: "real", "bonus", "mixed" (a split payment) or None (nothing)."""
        if self.real and self.bonus:
            return "mixed"
        return "real" if self.real else ("bonus" if self.bonus else None)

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
                      float(real - cash), float(bonus - promo), str(residual), float(cash if bonus_only else 0))


def escrow_part(escrow, bonus, cost):
    """Return a funded part or reject. A fill cannot consume more than the order holds."""
    total, promo, need = map(number, (escrow, bonus, cost))
    if not 0 < need <= total or promo > total:
        raise ValueError("insufficient_escrow")
    share = max(need - (total - promo), credit(need * promo / total))
    return {"bonus": float(share), "real": float(need - share)}


async def credit_proceeds(db, match, split, *, session=None, lease_bonus=True):
    """Credit a seller. Legacy documents can store explicit null; never overwrite an existing numeric amount.
    Bonus credited while the seller holds a free (level-0) business is counted on it (lease_bonus_earned) and
    taken back when the lease ends — `lease_bonus=False` for money that was not earned with the business
    (the sale of the player's own land or business)."""
    increments = split.increments()
    proj = {k: 1 for k in increments}
    if split.bonus:
        proj.update(id=1, wallet_address=1, email=1)
    user = await db.users.find_one(match, proj, session=session)
    if not user:
        return False
    for field in increments:
        if field in user and user[field] is None:
            await db.users.update_one({"_id": user["_id"], field: None}, {"$set": {field: 0}}, session=session)
    result = await db.users.update_one({"_id": user["_id"]}, {"$inc": increments}, session=session)
    if result.matched_count and split.bonus and lease_bonus:
        import zero_business
        await zero_business.note_lease_bonus(db, zero_business.user_identifiers(user), split.bonus, session=session)
    return bool(result.matched_count)


async def book_real_to_platform(db, operation_id, payer_id, amount, *, reason, reference,
                                destination=PLATFORM_ACCOUNT):
    """Post real the payer already paid in this transaction (debit_user_split / spot escrow) to a platform account.

    The payer's column was debited by the caller; the amount is put back and moved by a wallet command, so the
    wallet ledger carries one balanced pair (user → platform account) and the user ends where the caller left him.
    Idempotent by `operation_id` (wallet_operations). Runs inside the caller's transaction (atomic / wallet)."""
    from core import wallet
    units = micros(credit(amount)) if amount else 0
    if units <= 0:
        return None

    async def apply(cmd):
        restored = await cmd.db.users.update_one({"id": payer_id}, {"$inc": {"balance_ton": float(grams(units))}},
                                                 session=cmd.session)
        if not restored.matched_count:
            from fastapi import HTTPException
            raise HTTPException(409, "payer_missing")
        await cmd.move("real", wallet.user(payer_id), destination, units)
        return {"operation_id": operation_id, "units": units, "destination": destination}

    return await wallet.execute(db, operation_id, wallet.user(payer_id), reason, reference,
                                {"units": units, "destination": destination}, apply)


async def book_converted_real(db, operation_id, payer_id, split, *, reference, note="", kind="bonus_settlement_real"):
    """Platform's share of a resource sale that no player receives, booked once:
    • bonus_settlement_real — C9: the real part of a bonus-only payout (`split.converted_real`);
    • city_market_sale     — L3: the City Market's net proceeds (real part to the City treasury, ledger the whole net).
    Real goes to the City treasury by a wallet posting; the ledger entry is idempotent by `operation_id`."""
    import ledger
    from core import wallet
    if kind == "bonus_settlement_real":
        real = ton = split.converted_real
    else:
        real, ton = split.real, split.proceeds
    if not ton:
        return None
    op = wallet.key("platform_receipt", kind, operation_id)
    if real:
        await book_real_to_platform(db, op, payer_id, real, reason=kind, reference=reference)
    await ledger.record(db, kind, ton, real_ton=real, user_id=payer_id, ref=f"{operation_id}:{kind}",
                        operation_id=operation_id, note=note,
                        breakdown={"account": PLATFORM_ACCOUNT, "wallet_operation": op if real else None})
    return op
