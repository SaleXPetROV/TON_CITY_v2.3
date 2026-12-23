"""One T1 trial per account. Trial inputs exist only on the owning business.

The automatic listing still quotes the map price × 1.2. A completed sale,
upgrade or expiry closes the reservation without restoring eligibility.
"""
ZERO_PRICE_MULTIPLIER = 1.2
CITY_PER_TON = 1000


def owner_query(user_ids):
    ids = [i for i in user_ids if i]
    return {"owner": {"$in": ids}} if ids else {"owner": "__no_such_owner__"}


async def _real_businesses(db, user_ids):
    ids = [i for i in (user_ids or []) if i]
    docs = await db.businesses.find(
        {"$or": [owner_query(user_ids), {"rental_owner": {"$in": ids}}], "is_trial": {"$ne": True}},
        {"_id": 0, "id": 1, "level": 1, "is_zero_business": 1},
    ).to_list(200)
    return docs


async def count_real_businesses(db, user_ids) -> int:
    return len(await _real_businesses(db, user_ids))


async def get_zero_business(db, user_ids):
    """Return the user's level-0 business doc (full) or None."""
    return await db.businesses.find_one(
        {**owner_query(user_ids), "level": 0, "is_trial": {"$ne": True}},
        {"_id": 0},
    )


async def has_zero_business(db, user_ids) -> bool:
    return (await get_zero_business(db, user_ids)) is not None


def is_trial_type(business_type):
    """Only types recognized by the economy as T1 may receive a free trial."""
    from business_config import BUSINESSES, BUSINESS_KEY_MAP
    if not isinstance(business_type, str):
        return False
    cfg = BUSINESSES.get(BUSINESS_KEY_MAP.get(business_type, business_type)) or {}
    return cfg.get("tier") == 1


def is_admin_doc(user_doc) -> bool:
    """The admin: the is_admin flag, or the wallet set as ADMIN_WALLET (as get_current_user grants it)."""
    import os
    flag = (user_doc or {}).get("is_admin")
    if flag is True or (isinstance(flag, str) and flag.lower() in ("true", "1", "yes")):
        return True
    admin_wallet = (os.environ.get("ADMIN_WALLET_ADDRESS") or os.environ.get("ADMIN_WALLET") or "").lower()
    wallet = ((user_doc or {}).get("wallet_address") or (user_doc or {}).get("wallet_address_raw") or "").lower()
    return bool(admin_wallet) and wallet == admin_wallet


def zero_claim_active(user_doc) -> bool:
    return ((user_doc or {}).get("zero_trial_claim") or {}).get("status") == "active"


async def can_stake_zero(db, user_doc, user_ids, business_type=None, *, session=None) -> bool:
    """Eligibility is tied to the account, independent of browser or device. A player gets the free lease once;
    the admin (testing) may take it again whenever no lease of theirs is running, still only without own businesses."""
    admin = is_admin_doc(user_doc)
    if not user_doc or not user_doc.get("id") or (user_doc.get("has_graduated_zero") and not admin):
        return False
    used = zero_claim_active(user_doc) if admin else user_doc.get("zero_trial_claim") is not None
    if used or user_doc.get("tutorial_active") or user_doc.get("tutorial_status") == "in_progress":
        return False
    if business_type is not None and not is_trial_type(business_type):
        return False
    ids = list({i for i in [*user_ids, user_doc["id"], user_doc.get("wallet_address"),
                            user_doc.get("email"), user_doc.get("username")] if i})
    if await db.businesses.find_one({
        "$or": [{field: {"$in": ids}} for field in ("owner", "owner_wallet", "rental_owner")],
        "is_trial": {"$ne": True}, "tutorial": {"$ne": True},
    }, {"_id": 1}, session=session):
        return False
    if admin:
        return True
    # The old app deleted expired businesses. Its zero-cost receipt is still
    # evidence of the original grant even if no user-side marker was recorded.
    previous = await db.transactions.find_one({
        "user_id": user_doc["id"], "status": "completed", "amount_ton": 0, "amount_city": 0,
        "$or": [{"type": "zero_trial"}, {"type": "land_purchase", "island_id": "ton_island"},
                {"type": "business_build", "business_type": {"$exists": True}}],
    }, {"_id": 1}, session=session)
    return previous is None


async def should_credit_bonus(db, user_ids) -> bool:
    """Resource-sale proceeds go to bonus_balance when the seller has NO
    businesses at all, OR holds at least one level-0 business."""
    docs = await _real_businesses(db, user_ids)
    if len(docs) == 0:
        return True
    return any((d.get("level", 1) == 0) for d in docs)


def user_identifiers(user) -> set:
    if not user:
        return set()
    if isinstance(user, dict):
        values = (user.get("id"), user.get("wallet_address"), user.get("email"))
    else:
        values = (getattr(user, "id", None), getattr(user, "wallet_address", None), getattr(user, "email", None))
    return {v for v in values if v}


async def seller_paid_in_bonus(db, seller_ids) -> bool:
    """Owner's rule for every player-to-player resource sale (market lot, order book, tender delivery):
      • a seller with no business or a level-0 one is paid on the BONUS balance, whatever the buyer paid with;
      • a seller with a level 1+ business is paid in what the buyer paid with: real → real, bonus → bonus,
        a mixed payment → the net after tax in the same real/bonus proportion (core.settlement.settle).
    Free-business owners may still buy and sell resources."""
    return await should_credit_bonus(db, seller_ids)


async def note_lease_bonus(db, user_ids, amount, *, session=None) -> bool:
    """Count bonus a player earned while holding a free (level-0) business on that business
    (`lease_bonus_earned`): when the lease ends the business is taken back with this bonus
    (zero_lease._expire_zero_business). Gifts, quests, referrals and promo bonus are not counted."""
    ids = [i for i in (user_ids or []) if i]
    if not ids or not amount or amount <= 0:
        return False
    # lease_income_total — all the lease brought in (never lowered by spending; the lease reports show it)
    res = await db.businesses.update_one(_live_lease(ids), {"$inc": {"lease_bonus_earned": float(amount),
                                                                     "lease_income_total": float(amount)}},
                                         session=session)
    if res.modified_count:     # bonus debits look at this flag before touching businesses (cap_lease_bonus)
        await db.users.update_one({"$or": [{"id": {"$in": ids}}, {"wallet_address": {"$in": ids}}]},
                                  {"$set": {"lease_bonus_open": True}}, session=session)
    return bool(res.modified_count)


def _live_lease(ids):
    """The player's live free (level-0, non-trial) business."""
    return {**owner_query(ids), "level": 0, "is_zero_business": True, "is_trial": {"$ne": True}}


async def cap_lease_bonus(db, user_ids, bonus_after, *, session=None) -> None:
    """After any bonus debit: what is left of the bonus earned on the free business can never exceed the bonus the
    player still holds. Spent bonus stays spent; gifts or quest rewards received later are never counted as earned,
    so the lease-end clawback cannot take them."""
    ids = [i for i in (user_ids or []) if i]
    if not ids:
        return
    left = max(0.0, float(bonus_after or 0))
    await db.businesses.update_one({**_live_lease(ids), "lease_bonus_earned": {"$gt": left}},
                                   {"$set": {"lease_bonus_earned": left}}, session=session)


async def create_zero_listing(db, business, seller_user_id, seller_username, uuid_mod, datetime_mod, timezone_mod, *, session=None):
    """Auto-create the marketplace lot for a freshly claimed level-0 business.
    Price is FIXED at map_price * 1.2 at claim time. Returns the listing id.
    The `business` payload mirrors a normal sale listing (translated name,
    icon, tier, produces + production/day, consumes) so buyers see full data."""
    from business_config import get_production, get_consumption_breakdown
    try:
        from core.helpers import resolve_business_config
    except Exception:
        resolve_business_config = None
    map_price = float(business.get("zero_map_price", 0) or 0)
    price = round(map_price * ZERO_PRICE_MULTIPLIER, 6)
    listing_id = str(uuid_mod.uuid4())
    _bt = business.get("business_type")
    _cfg = (resolve_business_config(_bt) if resolve_business_config else {}) or {}
    _biz_payload = {
        "type": _bt,
        "level": 1,  # shown to buyers as a normal level-1 business
        "durability": 100,
        "xp": 0,
        "connections": 0,
        "icon": _cfg.get("icon", business.get("icon", "")),
        "name": _cfg.get("name", business.get("name", {})),
        "tier": _cfg.get("tier", business.get("tier", 1)),
        "produces": _cfg.get("produces", ""),
        "production_per_day": get_production(_bt, 1),
        "consumes": get_consumption_breakdown(_bt, 1),
    }
    listing = {
        "id": listing_id,
        "plot_id": business.get("plot_id"),
        "city_id": business.get("island_id") or business.get("city_id") or "ton_island",
        "city_name": "GRAM Island",
        "x": business.get("x"),
        "y": business.get("y"),
        "seller_id": seller_user_id,
        "seller_user_id": seller_user_id,
        "seller_username": seller_username or "Anonymous",
        "business_id": business.get("id"),
        "price": price,
        "original_price": map_price,
        "tax_amount": 0.0,
        "seller_receives": 0.0,
        "is_zero_business": True,
        "admin_proceeds": True,
        "locked_delist": True,
        "business": _biz_payload,
        "status": "active",
        "created_at": datetime_mod.now(timezone_mod.utc).isoformat(),
    }
    await db.land_listings.insert_one(listing.copy(), session=session)
    return listing_id, price


async def grant_zero_consumption(db, user_id, business_type, business_id=None, *, session=None):
    """The starter kit of a free lease: one day of the business's inputs, put on the player's warehouse once
    (owner's rule: a level-0 business works like a level-1 one — it produces into the warehouse; what the player
    sells is paid in bonus, taken back when the lease ends). `zero_trial` on the business marks the grant."""
    from business_config import get_consumption_breakdown, RESOURCE_TYPES
    if not business_id or not user_id or not is_trial_type(business_type):
        return {}
    reserved = await db.users.find_one({
        "id": user_id, "zero_trial_claim.business_id": business_id, "zero_trial_claim.status": "active",
    }, {"_id": 0, "zero_trial_claim.grant_id": 1}, session=session)
    grant_id = ((reserved or {}).get("zero_trial_claim") or {}).get("grant_id")   # an admin's repeat lease has its own
    if not grant_id:
        return {}
    inputs = {res: amount for res, amount in get_consumption_breakdown(business_type, 1).items()
              if res in RESOURCE_TYPES and amount > 0}
    if not inputs:
        return {}
    result = await db.businesses.update_one({
        "id": business_id, "owner": user_id, "business_type": business_type,
        "is_zero_business": True, "level": 0, "zero_trial": {"$exists": False},
    }, {"$set": {"zero_trial": {
        "grant_id": grant_id, "business_id": business_id, "user_id": user_id, "business_type": business_type,
        "initial_inputs": inputs,
    }}}, session=session)
    if not result.modified_count:
        return {}
    await db.users.update_one({"id": user_id}, {"$inc": {f"resources.{res}": amount for res, amount in inputs.items()}},
                              session=session)
    return inputs


async def clawback_lease_bonus(db, owner_key, business, *, session=None, reason="returned") -> float:
    """Close the trial while retaining a durable anti-replay receipt.

    Old lease bonuses were pooled with unrelated funds. There is no reliable
    unspent amount, so flag such records for reconciliation, never debit them.
    """
    if not owner_key or not business or not business.get("id") or business.get("owner") != owner_key:
        return 0.0
    if business.get("level") != 0 and not business.get("lease_ton_bonus"):
        return 0.0
    user = await db.users.find_one({"id": owner_key}, {"id": 1}, session=session)
    if not user:
        user = await db.users.find_one({"$or": [{"wallet_address": owner_key}, {"email": owner_key}]},
                                       {"id": 1}, session=session)
    if not user or not user.get("id"):
        return 0.0
    uid, bid = user["id"], business["id"]
    await db.users.update_one({"id": uid, "zero_trial_claim": None},
                              {"$set": {"zero_trial_claim": {"business_id": bid, "status": reason, "legacy": True}}},
                              session=session)
    await db.users.update_one({"id": uid, "zero_trial_claim.business_id": bid, "zero_trial_claim.status": "active"},
                              {"$set": {"zero_trial_claim.status": reason}}, session=session)
    if business.get("lease_ton_bonus"):
        await db.users.update_one({"id": uid, "zero_trial_review": None}, {"$set": {"zero_trial_review": {
            "business_id": bid, "legacy_bonus": business["lease_ton_bonus"], "reason": "mixed_legacy_bonus",
        }}}, session=session)
    await db.businesses.update_one({"id": bid, "owner": owner_key, "level": 0,
                                    "zero_trial.business_id": bid, "zero_trial.user_id": uid},
                                   {"$unset": {"zero_trial": ""}}, session=session)
    return 0.0


# ─── Localized notification: "your level-0 business was bought on the market" ──
ZERO_BOUGHT_NOTIF = {
    "en": {
        "title": "🏢 Business bought on the Marketplace",
        "message": "Your level-0 business was purchased by another player on the Marketplace.",
    },
    "ru": {
        "title": "🏢 Бизнес выкуплен на Маркетплейсе",
        "message": "Ваш бизнес нулевого уровня был выкуплен другим игроком на Маркетплейсе.",
    },
    "es": {
        "title": "🏢 Negocio comprado en el Mercado",
        "message": "Otro jugador compró tu negocio de nivel 0 en el Mercado.",
    },
    "zh": {
        "title": "🏢 企业在市场上被买走",
        "message": "您的0级企业被其他玩家在市场上买走了。",
    },
    "fr": {
        "title": "🏢 Entreprise achetée sur le Marché",
        "message": "Votre entreprise de niveau 0 a été achetée par un autre joueur sur le Marché.",
    },
    "de": {
        "title": "🏢 Unternehmen auf dem Marktplatz gekauft",
        "message": "Dein Level-0-Unternehmen wurde von einem anderen Spieler auf dem Marktplatz gekauft.",
    },
    "ja": {
        "title": "🏢 ビジネスがマーケットで購入されました",
        "message": "あなたのレベル0ビジネスが他のプレイヤーにマーケットプレイスで購入されました。",
    },
    "ko": {
        "title": "🏢 마켓에서 비즈니스가 판매됨",
        "message": "당신의 레벨 0 비즈니스가 마켓플레이스에서 다른 플레이어에게 구매되었습니다.",
    },
    "id": {
        "title": "🏢 Bisnis dibeli di Marketplace",
        "message": "Bisnis level-0 Anda dibeli oleh pemain lain di Marketplace.",
    },
}


async def notify_zero_bought(db, owner_user, uuid_mod, datetime_mod, timezone_mod, manager=None):
    """Insert a localized notification for the former owner + WS push."""
    if not owner_user:
        return
    lang = (owner_user.get("language") or "en")
    if lang not in ZERO_BOUGHT_NOTIF:
        lang = "en"
    txt = ZERO_BOUGHT_NOTIF[lang]
    from core.notify import notify_user
    await notify_user(db, owner_user, title=txt["title"], message=txt["message"],
                      type_key="zero_business_bought", priority="high")
