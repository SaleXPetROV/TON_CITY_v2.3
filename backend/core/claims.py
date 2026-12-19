"""Durable single-use claims and custody of spent-but-unsettled funds."""
from __future__ import annotations

from fastapi import HTTPException
from core import wallet
from core.money import grams


async def claim(cmd, collection, identity, **data):
    """Reusable claim id. Use only inside a wallet command with a domain unique key."""
    if await collection.find_one(identity, {"_id": 1}, session=cmd.session):
        raise HTTPException(409, "already_claimed")
    claim_id = wallet.key("claim", collection.name, identity)
    await collection.insert_one({**cmd.common, **identity, **data, "_id": claim_id, "claim_id": claim_id,
                                 "operation_id": cmd.id, "status": "committed"}, session=cmd.session)
    return claim_id


async def reserve(cmd, reference, source, asset, units, *, other_hold=0):
    """Debit a known source and keep the original asset and owner immutable."""
    hold_id = wallet.key("reserve", reference, source, asset)
    escrow = "escrow:" + hold_id
    await cmd.db.wallet_reserves.insert_one({
        **cmd.common, "_id": hold_id, "operation_id": cmd.id, "reference_id": reference,
        "source": source, "asset": asset, "account": escrow, "amount_micro": units,
        "remaining_micro": units, "status": "reserved",
    }, session=cmd.session)
    await cmd.move(asset, source, escrow, units, other_hold=other_hold)
    return hold_id


async def settle(cmd, hold_id, destinations=None):
    """Release back to source or settle exact parts in the reserved asset."""
    collection = cmd.db.wallet_reserves
    hold = await collection.find_one({"_id": hold_id, "status": "reserved"}, session=cmd.session)
    if not hold:
        raise HTTPException(409, "reserve_not_open")
    remaining = hold["remaining_micro"]
    releasing = destinations is None
    if releasing:
        destinations = [(hold["source"], remaining)]
    if not destinations or any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for _, v in destinations):
        raise HTTPException(422, "invalid_reserve_distribution")
    total = sum(v for _, v in destinations)
    if not 0 < total <= remaining:
        raise HTTPException(409, "reserve_exceeded")
    status = "released" if releasing else "settled" if total == remaining else "reserved"
    updated = await collection.update_one(
        {"_id": hold_id, "status": "reserved", "remaining_micro": remaining},
        {"$set": {"status": status, "last_operation_id": cmd.id, "updated_at": wallet.utc()},
         "$inc": {"remaining_micro": -total}}, session=cmd.session)
    if not updated.matched_count:
        raise HTTPException(409, "reserve_conflict")
    for destination, units in destinations:
        await cmd.move(hold["asset"], hold["account"], destination, units)
    return {"status": status, "amount": float(grams(int(total))), "remaining_micro": remaining - total}

