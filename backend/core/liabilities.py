"""Separate cash, restricted balances, and contingent commitments. Amounts in GRAM."""
from season import pool_ton


async def total(collection, field, query=None, fallback=0, absolute=False):
    expr = {"$ifNull":["$"+field, fallback]}
    if absolute:
        expr = {"$abs":expr}
    rows = await collection.aggregate([{"$match":query or {}},
        {"$group":{"_id":None, "total":{"$sum":expr}}}]).to_list(1)
    return round(float(rows[0]["total"] or 0), 9) if rows else 0.0


async def commitments(db, bonus):
    # Only mature cohorts with measured redemptions contribute to the estimate.
    issued = redeemed = 0
    async for cohort in db.bonus_redemption_cohorts.find({"closed":True}, {"issued":1,"redeemed":1}):
        principal, used = cohort.get("issued",0), cohort.get("redeemed",0)
        if principal > 0 and 0 <= used <= principal:
            issued += principal
            redeemed += used
    expected = round(bonus * redeemed / issued, 6) if issued else None
    seasons = rally = 0
    async for season in db.seasons.find({"status":{"$in":["published","paying"]}}):
        seasons += (season.get("payout_snapshot") or {}).get("total_prize_ton",pool_ton(season))
    async for campaign in db.promo_campaigns.find({"type":"referral_rally","status":{"$in":["active","finished"]}}):
        if campaign["status"] == "active":
            rally += sum((campaign.get("config") or {}).get("prizes_ton",[]))
        else:
            rally += sum(w.get("prize_ton",0) for w in campaign.get("winners",[]) if not w.get("paid"))
    founder = 0
    async for row in db.founder_pass_holdings.find({"status":"active"},{"max_payout":1,"paid_total":1}):
        founder += max(0,(row.get("max_payout") or 0)-(row.get("paid_total") or 0))
    partner = 0
    async for row in db.b2b_partners.find({},{"earn_total":1,"paid_total":1}):
        partner += max(0,(row.get("earn_total") or 0)-(row.get("paid_total") or 0))
    refunds = await total(db.transactions, "amount_ton", {"tx_type":"refund","status":{"$in":["pending","processing"]}}, "$amount", True)
    loans = await total(db.credits, "remaining", {"status":{"$in":["active","overdue"]}})
    activations = await total(db.transactions, "qualification_bonus", {"qualification_state":"hold"})
    # qualified referrals whose bonus waits for the referral pool (core.referral_qualification, C8)
    activations = round(activations + await total(db.qualified_referrals, "bonus",
                                                  {"paid": False, "payout_pending": {"$exists": True}}), 9)
    # Alliance treasuries (CITY): members' real and bonus contributions, paid back to players as bonus (H13)
    alliances = round(await total(db.alliances, "treasury_city", {"status": {"$ne": "disbanded"}}) / 1000, 9)
    from core import wallet
    founder_reserve = (await db.wallet_accounts.find_one({"_id": wallet.key("account", "pool:founder", "real")},
                                                         {"available": 1}) or {}).get("available", 0) / 1e6
    return {"season_pool":round(seasons,6), "rally_prizes":round(rally,6), "activation_ceiling":activations,
            "founder_ceiling":round(founder,6), "founder_reserve":round(founder_reserve,6),
            "b2b_outstanding":round(partner,6), "refunds_due":refunds,
            "alliance_treasury":round(alliances,6),
            "loan_receivables":loans, "bonus_face":round(bonus,6), "bonus_expected":expected,
            "cohort_issued":issued, "cohort_redeemed":redeemed,
            "stress_ceiling":round(seasons+rally+activations+founder+partner+refunds+alliances+bonus,6)}


async def snapshot(db, assets, real, bonus, pending):
    spot = await total(db.market_orders,"escrow_ton",{"status":"active"})
    promo = await total(db.market_orders,"escrow_bonus_ton",{"status":"active"})
    rental = await total(db.users,"frozen_ton")
    tender = await total(db.users,"frozen_city_for_tenders")/1000
    reserved = await total(db.wallet_reserves,"remaining_micro",{"asset":"real","status":"reserved"})/1e6
    deposits = await total(db.deposits,"amount_ton",{"status":{"$in":["completed","credited"]}})
    withdrawals = await total(db.transactions,"net_amount",
        {"tx_type":{"$in":["withdrawal","instant_withdrawal"]},"status":"completed"}, "$amount_ton", True)
    fees = await total(db.platform_ledger,"real_ton",{"dir":"in","kind":{"$in":[
        "market_tax","land_market_tax","tender_tax","withdrawal_fee","rental_commission","trade_tax"]}})
    treasury = await total(db.wallet_accounts,"available",{"asset":"real","account":{"$regex":"^treasury:"}})/1e6
    game = await commitments(db,bonus+promo)
    bank_reserves = await total(db.wallet_accounts,"available",{"asset":"real","account":{"$regex":"^pool:bank-"}})/1e6
    due = round(bank_reserves+real+pending+rental+max(0,spot-promo)+reserved+game["refunds_due"]+game["b2b_outstanding"],6)
    anchor = await db.cash_opening.find_one({"_id":"reconciled"})
    expected = None
    if anchor:
        # A reviewed opening contains the chain balance and cumulative flows at the same instant.
        expected = round(anchor["assets"] + deposits-anchor["deposits"] - withdrawals+anchor["withdrawals"]
                         + (anchor.get("external_net") or 0), 6)
    difference = None if expected is None or assets is None else round(assets-expected,6)
    return {"confirmed_deposits":deposits, "completed_withdrawals":withdrawals, "fees":fees,
            "treasury":treasury, "real_wallets":real, "pending_withdrawals":pending,
            "rental_escrow":rental, "spot_real":round(spot-promo,6), "spot_bonus":promo,
            "tender_in_wallets":round(tender,6), "wallet_reserves":reserved, "bank_reserves":bank_reserves, "claims":due,
            "expected_assets":expected, "difference":difference,
            "coverage_ratio":round(assets/due,6) if assets is not None and due else None}, game
