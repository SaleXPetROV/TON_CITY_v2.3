"""Jobs that run once when the server starts. Their order is at the end of the file."""
import os
import asyncio
from datetime import datetime, timezone

import smart_notify
import market_maker
import spot_market
import ui_i18n
import warehouse_spoilage as _warehouse_spoilage
from telegram_bot import init_telegram_bot
from core import bot_token, recipe_versions, role
from routes.wiki import seed as _wiki_seed
from api.base import db, logger, manager
from api.marketplace import _enrich_seller_usernames


# ==================== STARTUP TELEGRAM BOT TOKEN ====================

async def ensure_hot_query_indexes():
    """Indexes for the hot queries (core/db_indexes.py), in the background."""
    import asyncio as _asyncio
    from core.db_indexes import ensure_all as _ensure_all

    async def _run():
        try:
            await _ensure_all(db)
        except Exception as _e:
            logger.warning(f"index setup failed: {_e}")
    _asyncio.get_event_loop().create_task(_run())


async def translation_cache_cleanup():
    """One time: drop the old translation cache rows (every notification was kept forever); then one-off rows expire."""
    try:
        from translation_service import purge_legacy_once, purge_expired
        n = await purge_legacy_once(db)
        if n:
            logger.info(f"🧹 translation cache: {n} old one-off rows removed")
        await purge_expired(db)
    except Exception as e:
        logger.warning(f"translation cache cleanup: {e}")


async def fix_market_tier1_tails():
    """Give back tier-1 lot remainders that are not a multiple of 10 (nobody can buy them)."""
    try:
        n = await market_maker.fix_tier1_tails(db)
        if n:
            logger.info(f"📦 tier-1 lot tails returned to {n} seller(s)")
    except Exception as e:
        logger.warning(f"tier-1 tails fix: {e}")


async def fix_overfilled_tenders_on_start():
    """Tenders that say «10 ед./сутки» while their contracts deliver 30: the tender's amount follows the contracts."""
    try:
        from routes.tenders import fix_overfilled_tenders
        n = await fix_overfilled_tenders(db)
        if n:
            logger.info(f"📑 tender amounts synced with their contracts: {n}")
    except Exception as e:
        logger.warning(f"tender sync: {e}")


async def stop_t3_auto_activation_once():
    """The tutorial tier-3 reward used to wait for the first business purchase to switch its bonus on by itself
    (users.tutorial_pending_t3_auto_activate). Bonuses are activated ONLY by the player now: once, the waiting flag
    is removed from everybody — the gift stays in Resources → «Усилители» to be activated by hand."""
    try:
        if await db.game_settings.find_one({"type": "t3_auto_activation_off_v1"}, {"_id": 1}):
            return
        r = await db.users.update_many({"tutorial_pending_t3_auto_activate": {"$exists": True}},
                                       {"$unset": {"tutorial_pending_t3_auto_activate": ""}})
        await db.game_settings.insert_one({"type": "t3_auto_activation_off_v1", "players": r.modified_count,
                                           "at": datetime.now(timezone.utc).isoformat()})
        if r.modified_count:
            logger.info(f"🎁 tier-3 auto-activation flag removed for {r.modified_count} player(s)")
    except Exception as e:
        logger.warning(f"t3 auto-activation off: {e}")


async def give_back_t3_rewards_once():
    """The tier-3 reward (guide / «Путь новичка») used to switch its buff on by itself, so the resource vanished from
    the warehouse and could not be used for an upgrade. Now the player switches it on himself. Once: every player whose
    reward was used up that way gets the unit back (an auto-switched buff that still runs is taken off)."""
    try:
        if await db.game_settings.find_one({"type": "t3_reward_restore_v1"}, {"_id": 1}):
            return
        n = 0
        async for u in db.users.find({"tutorial_t3_reward_granted": True, "t3_reward_restored": {"$ne": True}},
                                     {"_id": 0, "id": 1, "tutorial_t3_reward_choice": 1, "resources": 1, "active_resource_buffs": 1}):
            choice = u.get("tutorial_t3_reward_choice")
            if not choice:
                continue
            if int(float((u.get("resources") or {}).get(f"{choice}_tutorial", 0) or 0)) >= 1:
                continue
            buffs = u.get("active_resource_buffs") or []
            mine = [b for b in buffs if b.get("resource_id") == choice]
            if any(not b.get("source") or b.get("source") == "player" for b in mine):
                continue                     # the player switched it on himself
            keep = [b for b in buffs if not (b.get("resource_id") == choice and b.get("source") in ("tutorial_reward", "guide_reward"))]
            await db.users.update_one({"id": u["id"]}, {"$inc": {f"resources.{choice}_tutorial": 1},
                                                        "$set": {"active_resource_buffs": keep, "t3_reward_restored": True},
                                                        "$unset": {"tutorial_pending_t3_auto_activate": ""}})
            n += 1
        await db.game_settings.insert_one({"type": "t3_reward_restore_v1", "players": n, "at": datetime.now(timezone.utc).isoformat()})
        if n:
            logger.info(f"🎁 tier-3 reward given back to {n} player(s)")
    except Exception as e:
        logger.warning(f"t3 reward give-back: {e}")


async def rename_t3_buffs_once():
    """Tier-3 buffs carry the RESOURCE's name now («Боевой протокол», not «Закалка»): fix the names kept in
    active buffs of players (idempotent — only rows that still hold an old name are touched)."""
    try:
        from routes.buffs import RESOURCE_BUFFS
        old = ["Разгон системы", "Золотой стандарт", "Лицензия оптовика", "Фортуна", "Закалка", "Эволюция", "Мост доверия"]
        n = 0
        async for u in db.users.find({"active_resource_buffs.buff_name": {"$in": old}}, {"_id": 0, "id": 1, "active_resource_buffs": 1}):
            arr = u.get("active_resource_buffs") or []
            for b in arr:
                rb = RESOURCE_BUFFS.get(str(b.get("resource_id") or "").replace("_tutorial", ""))
                if rb and b.get("buff_name") in old:
                    b["buff_name"] = rb["name"]
                    if "buff_description" in b:
                        b["buff_description"] = rb["description"]
            await db.users.update_one({"id": u["id"]}, {"$set": {"active_resource_buffs": arr}})
            n += 1
        if n:
            logger.info(f"🏷️ tier-3 buff names fixed for {n} player(s)")
    except Exception as e:
        logger.warning(f"t3 buff rename: {e}")


async def heal_frozen_escrow():
    """Fix tender escrow counters that drifted away from the contracts (money «frozen» with no contract)."""
    try:
        import frozen_tenders as _ft
        n = await _ft.heal_all(db)
        if n:
            logger.info(f"🧊 tender escrow healed for {n} player(s)")
    except Exception as e:
        logger.warning(f"tender escrow heal: {e}")


async def start_market_live():
    """Live «Купить» list in every open app (market_live.py): every process pushes the market diff to its sockets."""
    try:
        import market_live
        market_live.start(db, manager, _enrich_seller_usernames)
    except Exception as _e:
        logger.warning(f"market live failed to start: {_e}")


async def start_season():
    """«Сезоны»: indexes, the live prize pool in every open app, the auto finish at the end time, skin buffs copied
    onto every owner (also players who got a skin before its group had a buff)."""
    try:
        import season, skin_perks
        await season.ensure_indexes(db)
        from core.referral_qualification import indexes as referral_indexes
        await referral_indexes(db)
        if not role.is_jobs_process():
            season.start_pool_live(db, manager)
        if role.runs_jobs():
            season.start_auto_finish(db, manager)            # at the end time: results + prizes
            n = await skin_perks.sync_all(db)
            if n:
                logger.info(f"skin buffs: {n} owners updated")
    except Exception as _e:
        logger.warning(f"season start failed: {_e}")


async def warm_smart_notification_translations():
    """Translate smart-notification templates into all languages via
    LibreTranslate in the background (cached in smart_notif_i18n)."""
    if not os.environ.get("LIBRETRANSLATE_URL"):
        return
    import asyncio as _asyncio

    async def _warm():
        try:
            res = await smart_notify.warm_translations()
            logger.info(f"smart_notify: LibreTranslate templates ready {res}")
        except Exception as _e:
            logger.warning(f"smart_notify warm-up failed: {_e}")
    _asyncio.get_event_loop().create_task(_warm())


async def load_telegram_token():
    """Load Telegram bot token from DB on startup and initialize the bot.

    Reads from BOTH collections — some admin flows save the token in
    admin_settings.telegram_bot, others in game_settings.telegram_settings.
    We want it visible in os.environ regardless of which flow was used.

    The bot runs INSIDE this API process via webhook: incoming updates hit the
    `/api/telegram/webhook` endpoint, which acks Telegram instantly and does the
    heavy handling in a BackgroundTask. If a webhook URL is already stored, we
    re-register it here so the bot keeps working across restarts.
    """
    try:
        settings = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0})
        token_from_db = await bot_token.saved(db)
        # `TELEGRAM_BOT_TOKEN` from the env file takes priority over the DB
        # value — this lets ops rotate the token without having to log into
        # the admin panel. DB value is used only as a fallback for legacy
        # deployments that stored it via the admin UI.
        env_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if env_token:
            logger.info("✅ Telegram bot token loaded from env")
        elif token_from_db:
            os.environ["TELEGRAM_BOT_TOKEN"] = token_from_db
            logger.info("✅ Telegram bot token loaded from DB")

        # Initialize Telegram bot
        bot = await init_telegram_bot(db)
        logger.info("✅ Telegram bot initialized")

        # Auto-setup webhook if we have the URL AND a secret_token stored
        # (fresh path). Fall back to legacy no-secret setup only if the token
        # was never registered here.
        # Auto-setup webhook on startup. TELEGRAM_WEBHOOK_URL (env) takes
        # priority over the value stored in the DB — this lets ops repoint the
        # webhook at a proxy (Cloudflare Worker) without touching the admin UI,
        # and prevents a stale DB URL (e.g. the server's blocked domain) from
        # being re-applied on every boot.
        env_webhook = os.environ.get("TELEGRAM_WEBHOOK_URL", "").strip()
        stored_webhook = settings.get("webhook_url") if settings else None
        webhook_to_set = env_webhook or stored_webhook
        if webhook_to_set and role.runs_jobs():            # once per start, not once per process
            secret_token = (settings or {}).get("webhook_secret_token")
            result = await bot.setup_webhook(webhook_to_set, secret_token=secret_token)
            if result.get("success"):
                logger.info(f"✅ Telegram webhook auto-configured: {webhook_to_set}")
                # Persist the env-provided URL so the rest of the app (and the
                # admin panel) reflects what is actually registered.
                if env_webhook and env_webhook != stored_webhook:
                    await db.game_settings.update_one(
                        {"type": "telegram_settings"},
                        {"$set": {"type": "telegram_settings", "webhook_url": env_webhook}},
                        upsert=True,
                    )
            else:
                logger.warning(f"⚠️ Telegram webhook setup failed: {result.get('error')}")

    except Exception as e:
        logger.error(f"Failed to init telegram: {e}")


async def _deliveries_startup():
    try:
        import deliveries as _dl
        await _dl.ensure_indexes(db)
        _r = await _dl.retire_legacy(db)          # once: the removed oligarchs / supply routes leave nothing behind
        if _r:
            logger.info(f"retired oligarchs & supply routes: {_r}")
    except Exception as e:
        logger.warning(f"deliveries startup: {e}")


async def _tx_type_names_startup():
    """History: the names of operation types in the 8 other languages — made once by the server's LibreTranslate
    (ru → lang), kept in `tx_type_i18n`; runs in the background, nothing waits for it."""
    async def _go():
        try:
            from translation_service import libretranslate_configured
            if not libretranslate_configured():
                return
            from transaction_history import warm_type_names
            n = await warm_type_names(db)
            if n:
                logger.info(f"history type names translated by LibreTranslate: {n}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"history type names warm-up: {e}")
    asyncio.create_task(_go())


async def _blackout_startup():
    try:
        import blackout as _bk
        await _bk.ensure_indexes(db)
    except Exception as e:
        logger.warning(f"blackout indexes: {e}")
    # businesses that lost their storage size (bought on the marketplace from an old record): the warehouse fell to 50
    try:
        from business_config import get_storage_capacity as _gsc
        n = 0
        async for b in db.businesses.find({"$or": [{"storage.capacity": {"$exists": False}}, {"storage.capacity": None},
                                                   {"storage.capacity": {"$lte": 0}}]},
                                          {"_id": 0, "id": 1, "business_type": 1, "level": 1}):
            cap = _gsc(b.get("business_type"), int(b.get("level") or 0))
            if cap and b.get("id"):
                await db.businesses.update_one({"id": b["id"]}, {"$set": {"storage.capacity": cap}})
                n += 1
        if n:
            logger.info(f"🏭 storage size restored for {n} businesses")
    except Exception as e:
        logger.warning(f"storage repair: {e}")


async def _spot_startup():
    await spot_market.ensure_indexes(db)


async def _ui_i18n_startup():
    async def _go():
        try:
            from translation_service import libretranslate_configured
            if libretranslate_configured():
                n = await ui_i18n.warm(db)
                logger.info(f"ui texts by LibreTranslate: {n}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"ui texts warm-up: {e}")
    asyncio.create_task(_go())


async def _tg_delivery_indexes():
    try:
        import broadcast_order as _bo
        await _bo.ensure_indexes(db)
    except Exception as e:
        logger.warning(f"tg_delivery indexes: {e}")


async def _ip_watch_indexes():
    try:
        import ip_watch as _ipw
        await _ipw.ensure_indexes(db)
    except Exception as e:
        logger.warning(f"ip_watch indexes: {e}")


async def _willy_seed_on_start():
    """Willy GRAM's answer base that comes with the code → db.willy_answers (admin edits are never overwritten).
    Runs in the background: refreshing ~3 000 answers must not hold the server's start."""
    asyncio.create_task(_willy_seed_bg())


async def _willy_seed_bg():
    try:
        from willy.seed import refresh as _willy_refresh
        # under the cross-worker lease; remembers the recipe version the answers quote (M12/M14)
        _rv = recipe_versions._loaded[1] if recipe_versions._loaded and recipe_versions._loaded[0] == db.name else None
        n = await _willy_refresh(db, _rv, wait=180)
        if n is None:
            logger.info("🤖 Willy GRAM: another worker is seeding the answers")
            n = 0
        if n:
            logger.info(f"🤖 Willy GRAM: {n} answer(s) seeded/refreshed")
        from willy import index as _wi
        await _wi.get(db, force=True)          # warm the keyword index before the first question

        async def _first_meaning_index():
            h = await _wi.health()
            if h.get("ok") and (n or not h.get("answers")):
                logger.info(f"🤖 Willy GRAM meaning index rebuilt: {await _wi.service_rebuild(db)}")
        asyncio.create_task(_first_meaning_index())
    except Exception as e:
        logger.warning(f"Willy GRAM seed: {e}")


async def _wiki_seed_on_start():
    """Articles that come with the code → db.wiki_articles (admin edits are never overwritten)."""
    if role.runs_jobs():
        try:
            n = await _wiki_seed(db)
            if n:
                logger.info(f"📖 wiki: {n} article(s) seeded/refreshed")
        except Exception as e:
            logger.warning(f"wiki seed: {e}")
    # the wiki as it is in GitBook (sections, order, edited articles): the last sync's sections at once; the
    # scheduler leader runs a full sync soon after the start (the seed above may have put back the code's order)
    try:
        import wiki_gitbook as _wg
        await _wg.load(db)
    except Exception as e:
        logger.warning(f"wiki gitbook: {e}")


async def _spoilage_whole_units_on_start():
    """Once: amounts the old fractional spoilage left (0.729 of a tier-3 unit) become whole units again."""
    try:
        n = await _warehouse_spoilage.fix_fractional_resources(db)
        if n:
            logger.info(f"spoilage: fractional resources rounded up to whole units for {n} players")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"spoilage whole-units fix failed: {e}")


async def _willy_warm():
    """Every process keeps its own keyword index of Willy GRAM: warm it before the first question."""
    async def _go():
        try:
            from willy import index as _wi
            await _wi.get(db, force=True)
        except Exception as e:
            logger.warning(f"Willy GRAM index: {e}")
    asyncio.create_task(_go())


# The order of the jobs. Between the two lists server.py loads the production recipes.
# The ones in ONCE change or prepare the data: only the process that runs the background jobs does them.
ONCE = {
    ensure_hot_query_indexes, translation_cache_cleanup, fix_market_tier1_tails, fix_overfilled_tenders_on_start,
    stop_t3_auto_activation_once, give_back_t3_rewards_once, rename_t3_buffs_once, heal_frozen_escrow,
    warm_smart_notification_translations, _deliveries_startup, _tx_type_names_startup, _blackout_startup, _spot_startup,
    _ui_i18n_startup, _tg_delivery_indexes, _ip_watch_indexes, _willy_seed_on_start, _spoilage_whole_units_on_start,
}


def _mine(*jobs):
    return tuple(j for j in jobs if role.runs_jobs() or j not in ONCE)


BEFORE_RECIPES = _mine(
    ensure_hot_query_indexes, translation_cache_cleanup, fix_market_tier1_tails, fix_overfilled_tenders_on_start,
    stop_t3_auto_activation_once, give_back_t3_rewards_once, rename_t3_buffs_once, heal_frozen_escrow,
    start_market_live, start_season, warm_smart_notification_translations, load_telegram_token,
)
AFTER_RECIPES = _mine(
    _deliveries_startup, _tx_type_names_startup, _blackout_startup, _spot_startup, _ui_i18n_startup,
    _tg_delivery_indexes, _ip_watch_indexes, _willy_seed_on_start, _willy_warm, _wiki_seed_on_start,
    _spoilage_whole_units_on_start,
)
