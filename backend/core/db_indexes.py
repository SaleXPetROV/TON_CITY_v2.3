"""Every index the frequent queries need, in one place.

The rule: no action of a player and no background job may read a whole table that grows with the number of players
(checked with the MongoDB profiler on all endpoints; tests/test_speed_indexes.py keeps the most frequent ones so).

Created at the start of the background-jobs process. Each index is created separately and errors (already exists
with other options, FerretDB limits…) are only logged, so one problem never blocks the rest or the server start.
"""
import logging

logger = logging.getLogger(__name__)

# «a b -c» = one index over a, b ascending and c descending
INDEXES = {
    # the account behind a token: id / e-mail / wallet / nickname (the *_bidx ones with encrypted personal data)
    "users": ["id", "email", "wallet_address", "email_bidx", "wallet_address_bidx", "username", "telegram_id",
              "telegram_chat_id", "telegram_chat_id_bidx", "-created_at id", "last_login", "-mg_best_score",
              "onboarding_group"],
    # map, «Мои бизнесы», the production tick
    "businesses": ["id", "owner", "owner id", "owner_wallet", "owner_id", "rental_owner", "business_type", "plot_id",
                   "island_id x y", "city_id x y", "patron_id", "paused_reason", "level is_zero_business"],
    "plots": ["id", "owner", "island_id x y", "city_id x y", "business_id"],
    "land_listings": ["id", "status -created_at", "seller_id status", "seller_user_id", "business_id status", "plot_id"],
    "rentals": ["id", "renter_id status", "owner_id status", "business_id status", "status"],
    "rental_offers": ["id", "owner_id status", "business_id status", "status -created_at"],
    # market
    "market_listings": ["status is_bot", "seller_id status", "seller_email status", "status resource_type created_at", "sold_at"],
    "market_orders": ["id", "user_id status", "status resource"],
    "market_price_snapshots": ["ts"],
    "trade_history": ["-executed_at"],
    "mm_trades": ["-ts", "side user_id", "day"],
    # mm_daily.day / mm_inventory.resource are unique: market_maker.ensure_unique_indexes creates them
    # money
    "transactions": ["id", "tx_type status", "tx_type created_at", "status tx_type amount_ton", "tx_type seller_id", "status -needs_review_at", "user_id -created_at",
                     "user_wallet", "user_wallet_bidx", "-created_at"],
    "deposits": ["status created_at", "-created_at", "user_id"],
    "platform_ledger": ["user_id"],
    "treasury_parts": ["at"],                       # a few records, each lives a moment (core/treasury.py)
    "credits": ["id", "borrower_id status", "borrower_wallet", "collateral_business_id status", "status -created_at"],
    "resource_transactions": ["user_id period_id"],
    "production_retries": ["period_id status"],
    "production_batches": ["period_id"],            # a handful of records, removed when the minute is closed
    "economic_snapshots": ["type -timestamp", "period_id"],
    "reconciliation_runs": ["-at"],
    # contracts
    "contracts": ["id", "vassal_business_id status", "patron_business_id status", "patron_id status", "vassal_id status",
                  "buyer_id", "seller_id"],
    "supply_contracts": ["status id"],
    "tenders": ["id", "buyer_id status", "status -created_at"],
    "tender_contracts": ["id", "buyer_id status", "supplier_id status", "status", "tender_id"],
    "shipments": ["-created_at"],
    # notifications, presence
    "notifications": ["user_id -created_at", "user_id type telegram_sent", "type created_at"],
    "smart_tg_queue": ["deliver_after", "user_id kind ref"],
    "smart_notif_i18n": ["key lang"],
    "online_presence": ["user_id", "last_seen"],
    "telegram_mappings": ["chat_id", "last_activity_at"],
    "user_ips": ["last_seen"],
    "user_devices": ["last_seen"],
    "fingerprints": ["user_id", "visitor_id"],
    # quests, leagues, passes, games
    "user_task_status": ["user_id status", "status check_available_at"],
    "task_completions": ["user_id"],
    "league_members": ["week"],
    "city_pass_progress": ["season_id"],
    "city_pass_claims": ["season_id", "user_id season_id"],
    "alliances": ["id", "status -level"],
    "arcade_sessions": ["game day status"],
    "ad_views": ["ymid", "day source"],
    "mg_nft_grants": ["user_id", "nft_id"],
    "mg_user_rewards": ["reward_id"],
    "mg_user_boosters": ["booster_id status"],
    "mg_user_containers": ["container_id status", "status"],
    "demo_profiles": ["user_id"],
    # texts, settings
    "islands": ["id"],
    "game_settings": ["type"],
    "admin_settings": ["type"],
    "admin_stats": ["type"],
    "wiki_articles": ["slug"],
    "willy_answers": ["id"],
}


def keys_of(spec: str) -> list:
    return [(f.lstrip("-"), -1 if f.startswith("-") else 1) for f in spec.split()]


TICK_TABLES = ("businesses", "users", "contracts", "notifications", "market_listings", "supply_contracts", "tender_contracts",
               "production_retries", "production_batches", "resource_transactions")


async def ensure_tick(db) -> dict:
    """Only what the production tick reads by (tests, scripts)."""
    return await ensure_all(db, TICK_TABLES)


async def ensure_all(db, only=None) -> dict:
    created, failed = 0, 0
    for coll, specs in INDEXES.items():
        if only and coll not in only:
            continue
        try:
            existing = {tuple(i["key"].items()) async for i in db[coll].list_indexes()
                        if "partialFilterExpression" not in i and not i.get("sparse")}
        except Exception:
            existing = set()
        for spec in specs:
            keys = keys_of(spec)
            if tuple(keys) in existing:
                continue
            try:
                await db[coll].create_index(keys)
                created += 1
            except Exception as e:
                # the same fields are indexed with other options (unique, partial): a plain twin under its own name
                try:
                    await db[coll].create_index(keys, name="plain_" + "_".join(f for f, _ in keys))
                    created += 1
                except Exception:
                    failed += 1
                    logger.debug(f"index {coll} {spec}: {e}")
    logger.info(f"🗂 indexes ensured: {created} created, {failed} skipped")
    return {"ok": created, "skipped": failed}
