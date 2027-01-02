"""Start and stop of the server: indexes, migrations, the scheduler."""
import asyncio
from datetime import datetime, timedelta, timezone

import market_maker
import leagues
import reconciliation
from ton_integration import close_ton_client, init_ton_client
from background_tasks import init_scheduler, shutdown_scheduler, start_scheduler
from core.bg import spawn_bg
from core import bus, load_watch, long_jobs, presence, role
from core.shared_dict import ensure_indexes as ensure_shared_indexes
import jobs
from payment_monitor import stop_payment_monitor, init_payment_monitor
from scheduler_leader import shutdown_leader as _shutdown_leader, start_leader_loop as _start_leader_loop
from support_handler import auto_reclaim_inactive_chats, cleanup_empty_chats
from core.helpers import resolve_owner_keys
from core import loan_funding
from security_middleware import init_lockout_store
from routes.trash import refill_trash_piles as _refill_trash_piles
from routes.skins import seed_default_skins
from api.admin_buyout import _admin_buyout_apply_sale
from api.base import client, db, logger
from api.map_sales import _presale_annotate, _presale_get_doc
from api.referrers import repair_referrer_ids


async def _migrate_dedupe_plots() -> dict:
    """One-shot migration to remove duplicate owned plots at the same (island, x, y).

    Caused by a historic race in `/api/island/buy/{x}/{y}` where two simultaneous
    POSTs could both pass the "already owned?" check and both insert a plot doc.
    Strategy: keep the earliest by `purchased_at`, then for every later duplicate:
      • refund `price_ton` to its owner's `balance_ton`
      • delete the associated business doc (if any)
      • delete the duplicate plot
    Returns counters for logging. Idempotent — safe to call on every startup.
    """
    pipeline = [
        {"$match": {"owner": {"$type": "string"}, "island_id": {"$ne": None}}},
        {"$group": {
            "_id": {"island_id": "$island_id", "x": "$x", "y": "$y"},
            "docs": {"$push": {
                "id": "$id", "owner": "$owner", "purchased_at": "$purchased_at",
                "business_id": "$business_id", "price_ton": "$price_ton",
            }},
            "count": {"$sum": 1},
        }},
        {"$match": {"count": {"$gt": 1}}},
    ]
    refunded = 0
    plots_deleted = 0
    businesses_deleted = 0
    async for group in db.plots.aggregate(pipeline):
        docs = sorted(
            group["docs"],
            key=lambda d: d.get("purchased_at") or "",
        )
        # Keep first (earliest); drop the rest.
        keep, drops = docs[0], docs[1:]
        for d in drops:
            price = float(d.get("price_ton") or 0)
            u = None
            if price > 0 and d.get("owner"):
                owner_keys = await resolve_owner_keys(db, d["owner"])
                u = await db.users.find_one(
                    {"$or": [{"id": k} for k in owner_keys]
                            + [{"email": k} for k in owner_keys]
                            + [{"wallet_address": k} for k in owner_keys]},
                    {"_id": 1, "id": 1},
                )

            import ledger

            async def _drop(session, d=d, u=u, price=price):
                # The refund is a platform payout: one ledger posting per duplicate plot (idempotent by plot id),
                # committed together with the refund and the removal. A repeated start pays nothing twice.
                paid = False
                if u:
                    paid = await ledger.record(db, "plot_refund", price, user_id=u.get("id"), ref=d["id"],
                                               operation_id="plot-dedupe:" + str(d["id"]), session=session,
                                               note="Возврат за дублированный участок")
                    if paid:
                        await db.users.update_one({"_id": u["_id"]}, {"$inc": {"balance_ton": price}}, session=session)
                biz = 0
                if d.get("business_id"):
                    biz = (await db.businesses.delete_one({"id": d["business_id"]}, session=session)).deleted_count
                gone = (await db.plots.delete_one({"id": d["id"]}, session=session)).deleted_count
                return paid, biz, gone

            from core import wallet as _wallet
            paid, biz, gone = await _wallet.transact(db, _drop)
            if paid:
                refunded += 1
                try:
                    from b2b_partners import reverse_earnings
                    await reverse_earnings(db, ref=d["id"], reason="plot_refund")
                except Exception as _rv:
                    logger.warning("[plot-dedupe] partner reversal failed for %s: %s", d.get("id"), _rv)
            businesses_deleted += biz
            plots_deleted += gone
        logger.warning(
            "[plot-dedupe] kept %s at (%s,%s,%s); dropped %s duplicates",
            keep.get("id"), group["_id"].get("island_id"),
            group["_id"].get("x"), group["_id"].get("y"), len(drops),
        )
    if plots_deleted or businesses_deleted or refunded:
        logger.warning(
            "[plot-dedupe] migration done: %s duplicate plots removed, %s businesses cleared, %s refunds",
            plots_deleted, businesses_deleted, refunded,
        )
    return {"plots_deleted": plots_deleted, "businesses_deleted": businesses_deleted, "refunded": refunded}


async def _unique_owned_plots():
    await db.plots.create_index(
        [("island_id", 1), ("x", 1), ("y", 1)],
        unique=True,
        partialFilterExpression={"owner": {"$type": "string"}},
        name="uniq_island_xy_owned",
    )


async def startup_event():
    from core.partner_returns import indexes as return_indexes
    await return_indexes(db)
    await loan_funding.indexes(db)
    await db.plot_cells.create_index([("city",1),("x",1),("y",1)],unique=True)
    try:                                         # one owner per cell: the guard of simultaneous purchases
        await _unique_owned_plots()
    except Exception as e:                       # old duplicates: once_on_start() merges them and creates it
        logger.warning(f"plot unique index: {e}")
    await db.task_completions.create_index([("user_id",1),("task_id",1),("period_id",1)],unique=True,
                                            partialFilterExpression={"period_id":{"$type":"string"}})
    from market_maker import BUY_ORDER
    await db.market_listings.create_index([("status", 1), *BUY_ORDER])
    await db.market_listings.create_index("id")
    await db.partner_program_progress.create_index([("program_id", 1), ("user_id", 1), ("period_id", 1)],
        unique=True, partialFilterExpression={"period_id": {"$exists": True}})
    await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
    await market_maker.ensure_unique_indexes(db)
    """Initialize services on startup"""
    logger.info("🚀 Starting GRAM City Builder API...")
    await ensure_shared_indexes(db)
    try:
        logger.info("🔗 processes are connected through %s", await bus.start(db))
    except Exception as _e:
        logger.error(f"bus start failed: {_e}")
    if not role.is_jobs_process():
        presence.start(db)
        load_watch.start(db)
    from security.security_router import _ensure_passkey_indexes
    await _ensure_passkey_indexes(db)

    # Email delivery config diagnostics (secret-free). Surfaces the #1 prod
    # email failure — an unverified SENDER_EMAIL domain — directly in the boot
    # logs so it can be spotted without triggering a real password reset.
    try:
        from email_service import email_startup_diagnostics
        email_startup_diagnostics()
    except Exception as _e:
        logger.warning(f"email diagnostics failed: {_e}")

    # S3: initialize MongoDB-backed brute-force lockout store + indexes
    init_lockout_store(db)

    # F12: TTL index on admin_audit_log — auto-expire entries after 90 days
    # so the collection can't grow unbounded.
    try:
        await db.admin_audit_log.create_index("timestamp", expireAfterSeconds=60 * 60 * 24 * 90)
    except Exception as _e:
        logger.warning(f"admin_audit_log TTL index setup: {_e}")

    # Telegram lookup indexes — WITHOUT these, every bot click/message does a
    # full collection scan on users / telegram_mappings, which at ~20k users
    # blocks handlers for 10-14s and causes "Answer callback error". Idempotent.
    try:
        await db.telegram_mappings.create_index("chat_id")
        await db.users.create_index("telegram_chat_id")
        logger.info("✅ Telegram lookup indexes ensured")
    except Exception as _e:
        logger.warning(f"telegram index setup: {_e}")

    # Security (Part 4): atomic "1 wallet → 1 account" guarantee. A partial
    # UNIQUE index on raw_address (only for string values, so many null/absent
    # rows are allowed) makes it impossible to bind the same wallet to two
    # accounts even under a race — the second insert/update fails at the DB.
    try:
        await db.users.create_index(
            "raw_address",
            unique=True,
            partialFilterExpression={"raw_address": {"$type": "string"}},
            name="uniq_wallet_raw_address",
        )
        logger.info("✅ Users: unique index on raw_address is active")
    except Exception as _e:
        logger.warning(f"raw_address unique index setup: {_e}")
    
    # Initialize TON client
    try:
        await init_ton_client()
        logger.info("✅ GRAM Mainnet client initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize GRAM client: {e}")
    
    # Initialize and start scheduler — ONLY ON THE LEADER WORKER.
    # gunicorn -w N spawns N processes; without leader election every worker
    # ran the scheduler independently and produced N duplicate side-effects
    # (4× low-resource Telegram notifications, 4× tender clearings, etc.).
    # `start_leader_loop` polls a Mongo lock; the winner runs the scheduler,
    # losers wait until the leader dies or yields.
    async def _start_scheduler_on_lead():
        try:
            init_scheduler()
            start_scheduler()
            long_jobs.start_worker(db)
            try:
                from background_tasks import scheduler as _bgsched
                from apscheduler.triggers.interval import IntervalTrigger as _IT
                if _bgsched:
                    _bgsched.add_job(auto_reclaim_inactive_chats, _IT(minutes=5), id="support_auto_reclaim", replace_existing=True)

                    from core.market_price_reference import publish_daily
                    _bgsched.add_job(publish_daily, "cron", args=[db], hour=0, minute=0, timezone="UTC",
                                     next_run_time=datetime.now(timezone.utc), id="market_reference_daily",
                                     replace_existing=True, coalesce=True, max_instances=1)

                    async def _city_market_cycle():
                        try:
                            await market_maker.run_cycle(db, _admin_buyout_apply_sale)
                        except Exception as _mme:
                            logger.warning(f"city market cycle failed: {_mme}")
                    _bgsched.add_job(_city_market_cycle, _IT(minutes=5), id="city_market_cycle",
                                     replace_existing=True, coalesce=True, max_instances=1)

                    _gb_first = {"run": True}

                    async def _gitbook_wiki_sync():
                        # the Справочник from GitBook (wiki_gitbook.py); the first run after a start is a full one
                        try:
                            import wiki_gitbook as _wg
                            if _wg.configured():
                                await _wg.sync(db, force=_gb_first["run"])
                                _gb_first["run"] = False
                        except Exception as _gbe:
                            logger.warning(f"gitbook wiki sync failed: {_gbe}")
                    _bgsched.add_job(_gitbook_wiki_sync, _IT(minutes=10), id="gitbook_wiki_sync",
                                     next_run_time=datetime.now(timezone.utc) + timedelta(seconds=30),
                                     replace_existing=True, coalesce=True, max_instances=1)

                    async def _guide_reminders():
                        try:
                            import guide_reminders
                            await guide_reminders.tick(db)
                        except Exception as _gre:
                            logger.warning(f"guide reminders failed: {_gre}")
                    _bgsched.add_job(_guide_reminders, _IT(minutes=10), id="guide_reminders",
                                     replace_existing=True, coalesce=True, max_instances=1)

                    async def _tender_reminders_cycle():
                        try:
                            import tender_reminders
                            await tender_reminders.run(db)
                        except Exception as _tre:
                            logger.warning(f"tender reminders cycle failed: {_tre}")
                    _bgsched.add_job(_tender_reminders_cycle, _IT(minutes=30), id="tender_reminders_cycle",
                                     replace_existing=True, coalesce=True, max_instances=1)

                    async def _translation_cache_purge():
                        try:
                            from translation_service import purge_expired
                            await purge_expired(db)
                        except Exception as _tce:
                            logger.debug(f"translation cache purge failed: {_tce}")
                    async def _willy_night():
                        # 04:00 МСК, only if the answer base was edited: rebuild the meaning index, trim the log
                        try:
                            _msk = datetime.now(timezone.utc) + timedelta(hours=3)
                            if _msk.hour != 4:
                                return
                            from willy.routes import nightly as _wn
                            _r = await _wn(db)
                            logger.info(f"🤖 Willy GRAM night: {_r}")
                        except Exception as _we:
                            logger.warning(f"Willy GRAM night failed: {_we}")
                    async def _multi_ip_report():
                        # the daily file «Мульти-аккаунты» to the admins' Telegram, at the time set in the admin
                        try:
                            import ip_watch as _ipw
                            _r = await _ipw.send_scheduled(db)
                            if _r:
                                logger.info(f"🕵️ multi-IP report: {_r}")
                        except Exception as _me:
                            logger.warning(f"multi-IP report failed: {_me}")
                    _bgsched.add_job(_multi_ip_report, _IT(minutes=5), id="multi_ip_report", replace_existing=True,
                                     coalesce=True, max_instances=1)

                    async def _blackout_tick():
                        # Блэкаут острова: end the one whose time is over, start one when it is due
                        try:
                            import blackout as _bk
                            _r = await _bk.tick(db)
                            if _r:
                                logger.info(f"⚡ blackout: {_r}")
                        except Exception as _be:
                            logger.warning(f"blackout tick failed: {_be}")
                    _bgsched.add_job(_blackout_tick, _IT(minutes=1), id="blackout_tick", replace_existing=True,
                                     coalesce=True, max_instances=1)

                    async def _deliveries_tick():
                        # Доставка по контрактам: trucks arrive, goods unload, dark roads hold the trucks
                        try:
                            import deliveries as _dl
                            _r = await _dl.tick(db)
                            if any(_r.values()):
                                logger.info(f"🚚 deliveries: {_r}")
                        except Exception as _de2:
                            logger.warning(f"deliveries tick failed: {_de2}")
                    _bgsched.add_job(_deliveries_tick, _IT(minutes=1), id="deliveries_tick", replace_existing=True,
                                     coalesce=True, max_instances=1)
                    _bgsched.add_job(_willy_night, _IT(minutes=60), id="willy_night", replace_existing=True,
                                     coalesce=True, max_instances=1)
                    _bgsched.add_job(_translation_cache_purge, _IT(minutes=5), id="translation_cache_purge",
                                     replace_existing=True, coalesce=True, max_instances=1)

                    async def _league_finalize():
                        try:
                            await leagues.finalize_due(db)
                        except Exception as _le:
                            logger.warning(f"league finalize failed: {_le}")
                    async def _ensure_new_city_map():
                        try:
                            from city_switch import ensure_new_city_map
                            await ensure_new_city_map(db, wait=False)
                        except Exception as _me:
                            logger.error(f"new city map migration failed: {_me}")
                        try:                    # undo earlier mistaken re-runs: businesses back on their lots, owners back
                            import city_repair
                            await city_repair.repair(db)
                        except Exception as _re:
                            logger.error(f"city map repair failed: {_re}")
                    asyncio.create_task(_ensure_new_city_map())

                    async def _normalize_owners():
                        """owner / seller references stored as wallet or e-mail -> user id (once, idempotent)"""
                        try:
                            from scripts import normalize_owner_ids as _no
                            await _no.run(True, db)
                        except Exception as _ne:
                            logger.warning(f"owner id normalization skipped: {_ne}")
                    asyncio.create_task(_normalize_owners())

                    async def _minigame_finalize():
                        try:
                            import minigames as _mg
                            await _mg.finalize(db)
                        except Exception as _mge:
                            logger.warning(f"minigame finalize failed: {_mge}")
                    _bgsched.add_job(_minigame_finalize, _IT(minutes=10), id="minigame_finalize", replace_existing=True)

                    async def _minigame_rewards_setup():
                        try:
                            import minigame_rewards as _mr
                            import minigames as _mg_docs
                            if await _mg_docs.apply_docs_games_once(db):
                                logger.info("games: the Sorter and the chests of a good game switched off (player's guide: 9 games, no chests)")
                            await _mr.ensure_indexes(db)
                            made = await _mr.seed_defaults(db)
                            if any(made.values()):
                                logger.info(f"minigame rewards: starting set created {made}")
                            import games_hub as _gh_seed
                            n_arc = await _gh_seed.seed_arcade_rewards(db)
                            if n_arc:
                                logger.info(f"games hub: starting rewards of the Arcade games created {n_arc}")
                            import game_nfts as _gn_seed
                            n_tot = await _gn_seed.backfill_totals(db)
                            if n_tot:
                                logger.info(f"game NFTs: total points of {n_tot} player-games restored from the past weeks")
                        except Exception as _mse:
                            logger.warning(f"minigame rewards setup failed: {_mse}")
                    asyncio.create_task(_minigame_rewards_setup())

                    async def _presale_drop_stale():
                        """Once per start: presale plots of an older map layout (the cell is now another business /
                        empty) are dropped from the presale — they are neither shown nor counted nor buyable."""
                        try:
                            doc = await _presale_get_doc() or {}
                            if not doc.get("selected_plots"):
                                return
                            ann = await _presale_annotate(doc)
                            keep = [{k: v for k, v in p_.items() if k not in ("sold", "stale")} for p_ in ann if not p_.get("stale")]
                            if len(keep) < len(ann):
                                await db.admin_settings.update_one({"type": "presale"}, {"$set": {"selected_plots": keep}})
                                logger.info(f"presale: {len(ann) - len(keep)} plots of an older map layout removed")
                        except Exception as _pse:
                            logger.warning(f"presale stale cleanup failed: {_pse}")
                    asyncio.create_task(_presale_drop_stale())
                    try:
                        import arcade as _arc
                        asyncio.create_task(_arc.ensure_indexes(db))
                        import announcement_i18n as _ai18n_idx
                        asyncio.create_task(_ai18n_idx.ensure_indexes(db))
                        import ledger as _ldg
                        asyncio.create_task(_ldg.ensure_indexes(db))
                        import market_analytics as _mka_s

                        async def _mka_setup():
                            try:
                                await _mka_s.ensure_indexes(db)
                                await _mka_s.backfill(db)
                            except Exception as _mke:
                                logger.warning(f"market analytics setup: {_mke}")
                        asyncio.create_task(_mka_setup())
                    except Exception as _arce:
                        logger.warning(f"arcade indexes: {_arce}")

                    async def _minigame_boosters_expire():
                        try:
                            import minigame_rewards as _mr
                            await _mr.expire_boosters(db)
                        except Exception as _mbe:
                            logger.warning(f"minigame boosters expiry failed: {_mbe}")
                    _bgsched.add_job(_minigame_boosters_expire, _IT(minutes=10), id="minigame_boosters_expire", replace_existing=True)

                    async def _minigame_nft_queue():
                        try:
                            import minigame_rewards as _mr
                            r = await _mr.process_nft_queue(db)
                            if any(r.values()):
                                logger.info(f"minigame NFT queue: {r}")
                        except Exception as _mne:
                            logger.warning(f"minigame NFT queue failed: {_mne}")
                    _bgsched.add_job(_minigame_nft_queue, _IT(minutes=5), id="minigame_nft_queue", replace_existing=True)

                    async def _minigame_open_chests():
                        # chests are never left closed: open those that waited for warehouse room (+ older closed ones)
                        try:
                            import minigame_rewards as _mr
                            r = await _mr.open_waiting_containers(db)
                            if r.get("opened"):
                                logger.info(f"minigame chests opened in background: {r}")
                        except Exception as _moe:
                            logger.warning(f"minigame chests open failed: {_moe}")
                    _bgsched.add_job(_minigame_open_chests, _IT(minutes=10), id="minigame_open_chests", replace_existing=True)

                    async def _alliances_maintenance():
                        # requests expire, inactive leaders are replaced, one-member alliances are disbanded
                        try:
                            import alliances as _al
                            await _al.ensure_indexes(db)
                            r = await _al.maintenance(db)
                            if any(r.values()):
                                logger.info(f"alliances maintenance: {r}")
                        except Exception as _ae:
                            logger.warning(f"alliances maintenance failed: {_ae}")
                    _bgsched.add_job(_alliances_maintenance, _IT(minutes=10), id="alliances_maintenance", replace_existing=True)

                    async def _booster_offers_expiry():
                        # a booster that did not fit (inventory full) and was not decided in 7 days → $CITY on the bonus
                        try:
                            import boosters as _bo
                            await _bo.ensure_indexes(db)
                            n = await _bo.expire_offers(db)
                            if n:
                                logger.info(f"booster offers auto-exchanged for {n} player(s)")
                        except Exception as _be:
                            logger.warning(f"booster offers expiry failed: {_be}")
                    async def _city_waves():
                        try:
                            import city_waves as _cw
                            await _cw.check(db)
                        except Exception as _cwe:
                            logger.warning(f"city waves check failed: {_cwe}")
                    _bgsched.add_job(_city_waves, _IT(minutes=1), id="city_waves", replace_existing=True)
                    _bgsched.add_job(_booster_offers_expiry, _IT(minutes=10), id="booster_offers_expiry", replace_existing=True)

                    async def _treasury_parts():
                        # normally added to the totals right after each purchase; here — what a stopped process left
                        from core import treasury
                        await treasury.fold(db)
                    _bgsched.add_job(_treasury_parts, _IT(seconds=20), id="treasury_parts", replace_existing=True,
                                     coalesce=True, max_instances=1)

                    async def _load_watch():
                        # the admins are told when the server becomes slow, overloaded or stops producing
                        try:
                            await load_watch.check(db)
                        except Exception as _lwe:
                            logger.warning(f"load watch failed: {_lwe}")
                    _bgsched.add_job(_load_watch, _IT(minutes=1), id="load_watch", replace_existing=True,
                                     coalesce=True, max_instances=1)

                    async def _tg_avatars():
                        # Telegram profile photos as avatars for players who did not set their own
                        try:
                            from core import tg_avatar as _ta
                            r = await _ta.refresh_due(db)
                            if r.get("updated"):
                                logger.info(f"telegram avatars: {r}")
                        except Exception as _te:
                            logger.warning(f"telegram avatars failed: {_te}")
                    _bgsched.add_job(_tg_avatars, _IT(minutes=30), id="telegram_avatars", replace_existing=True)
                    asyncio.create_task(_minigame_open_chests())

                    async def _rental_settle():
                        try:
                            import rental as _r
                            await _r.settle(db)
                        except Exception as _re:
                            logger.warning(f"rental settle failed: {_re}")
                    _bgsched.add_job(_rental_settle, _IT(minutes=15), id="rental_settle", replace_existing=True)
                    _bgsched.add_job(_league_finalize, _IT(minutes=10), id="league_finalize",
                                     replace_existing=True, coalesce=True, max_instances=1)

                    async def _reconciliation_daily():
                        try:
                            await reconciliation.daily_check(db)
                        except Exception as _re:
                            logger.warning(f"reconciliation daily check failed: {_re}")
                    _bgsched.add_job(_reconciliation_daily, _IT(hours=24), id="reconciliation_daily",
                                     replace_existing=True, coalesce=True, max_instances=1)
                    # support chats are never closed automatically (owner's decision): an agent may join hours after the
                    # user wrote, the chat must still be open — only the agent or the user closes it
                    logger.info("✅ Support auto-reclaim job scheduled (every 5 min); support chats are not auto-closed")

                    # Trash piles: refill every 4h48m. `next_run_time=now` triggers
                    # an immediate first run so the map has piles from the moment
                    # the leader takes over (or on cold start).
                    async def _trash_tick():
                        try:
                            await _refill_trash_piles(db)
                        except Exception as _e:
                            logger.warning(f"trash-spawn tick failed: {_e}")
                    from datetime import datetime as _dt, timezone as _tz
                    _bgsched.add_job(
                        _trash_tick,
                        _IT(hours=4, minutes=48),
                        id="trash_spawn",
                        replace_existing=True,
                        next_run_time=_dt.now(_tz.utc),
                        misfire_grace_time=3600,
                        coalesce=True,
                        jitter=1080,
                    )
                    logger.info("✅ Trash-pile spawn job scheduled (every 4h48m ±18m jitter, first run: now)")

                    # Repost-story tasks: auto-credit the reward once the 23h
                    # timer elapses — fully server-side, even if the user never
                    # reopens the app.
                    async def _story_autocredit_tick():
                        try:
                            from routes.tasks import process_expired_story_tasks
                            n = await process_expired_story_tasks(db)
                            if n:
                                logger.info(f"repost-story auto-credit: {n} task(s) rewarded")
                        except Exception as _e:
                            logger.warning(f"repost-story auto-credit tick failed: {_e}")
                    _bgsched.add_job(
                        _story_autocredit_tick,
                        _IT(minutes=5),
                        id="repost_story_autocredit",
                        replace_existing=True,
                        next_run_time=_dt.now(_tz.utc),
                        coalesce=True,
                        misfire_grace_time=300,
                    )
                    logger.info("✅ Repost-story auto-credit job scheduled (every 1 min)")
            except Exception as _e:
                logger.warning(f"Could not schedule support auto-reclaim: {_e}")
            try:
                removed = await cleanup_empty_chats()
                if removed:
                    logger.info(f"✅ Cleaned up {removed} empty support chats on startup")
            except Exception as _e:
                logger.warning(f"Could not cleanup empty support chats: {_e}")
            logger.info("✅ Background task scheduler started (leader)")
        except Exception as e:
            logger.error(f"❌ Failed to start scheduler: {e}")

    def _stop_scheduler_on_lose():
        long_jobs.stop_worker()
        try:
            shutdown_scheduler()
            logger.info("⏸ Background task scheduler stopped (leader lost)")
        except Exception as e:
            logger.error(f"❌ Failed to stop scheduler: {e}")

    if not role.is_jobs_process():       # what the first players would otherwise wait for together
        try:
            import quests
            await quests.get_templates()
        except Exception as e:
            logger.warning(f"quest templates are not warm: {e}")
        from routes.leaderboard import ranking
        spawn_bg(ranking(db, "balance_ton"), "leaderboard")

    if role.runs_jobs():
        await once_on_start()
        try:
            _start_leader_loop(db, _start_scheduler_on_lead, _stop_scheduler_on_lose)
            logger.info("✅ Scheduler leader-election loop started")
        except Exception as e:
            logger.error(f"❌ Failed to start scheduler leader loop: {e}")
        # Payment monitor: reads the chain only in the process that holds the leader lock
        try:
            await init_payment_monitor(db)
            logger.info("✅ GRAM Payment Monitor started")
        except Exception as e:
            logger.error(f"❌ Failed to start payment monitor: {e}")
    else:
        jobs.supervise(db)               # the background jobs live in a process of their own (jobs.py)

    # Anti-fraud: TTL index на fingerprints (auto-delete после 30 дней)
    try:
        from antifraud import ensure_ttl_index
        await ensure_ttl_index(db, ttl_days=30)
    except Exception as e:
        logger.error(f"❌ Failed to create antifraud TTL index: {e}")


async def once_on_start():
    """Repairs and migrations of the data: once per start of the server, in the process that runs the jobs."""
    # Business skins: ensure indexes + seed default (standard + crazy) bio_farm skins
    try:
        await seed_default_skins(db)
    except Exception as _e:
        logger.warning(f"seed_default_skins failed: {_e}")

    # Mnemonic encryption: migrate legacy plaintext → Fernet-encrypted
    try:
        from mnemonic_crypto import migrate_plaintext_to_encrypted
        stats = await migrate_plaintext_to_encrypted(db)
        if stats.get("status") == "done":
            logger.info(
                "✅ Mnemonic encryption migration: %s admin_settings, %s admin_wallets",
                stats.get("admin_settings", 0), stats.get("admin_wallets", 0)
            )
        elif stats.get("status") == "skipped":
            logger.info("ℹ Mnemonic encryption skipped: %s", stats.get("reason"))
    except Exception as e:
        logger.error(f"❌ Mnemonic encryption migration failed: {e}")

    # Plot uniqueness — guard against race-condition double-purchases
    # (two users buying the same (island, x, y) at the same instant).
    try:
        await _migrate_dedupe_plots()
        # a cell bought on the new city map got a 2nd record next to its free one — drop the free twins
        from core.plots import drop_free_duplicates as _dfd, ensure_business_ids as _ebi
        _bi = await _ebi(db)                         # every business keeps its own unique id
        if _bi.get("fixed") or _bi.get("duplicates"):
            logger.warning("Businesses: ids given %s, duplicate ids %s", _bi.get("fixed"), _bi.get("duplicates"))
        _n = await _dfd(db)
        if _n:
            logger.info("✅ Plots: removed %d free duplicate records of owned cells", _n)
        await _unique_owned_plots()
        logger.info("✅ Plots: unique index on (island_id, x, y) for owned plots is active")
    except Exception as e:
        logger.error(f"❌ Failed to create plot unique index: {e}")

    # Announcement pictures kept as data: URIs (copied into every player's notification) → stored files.
    async def _announcement_media_cleanup():
        try:
            from core.media import migrate_old_announcements
            await migrate_old_announcements(db)
        except Exception as e:
            logger.warning(f"announcement picture cleanup skipped: {e}")
    asyncio.create_task(_announcement_media_cleanup())

    async def _referral_repair():
        try:
            await asyncio.sleep(20)
            await repair_referrer_ids()
        except Exception as e:
            logger.warning(f"referral repair skipped: {e}")
    asyncio.create_task(_referral_repair())

    # One-time migration: existing Google users have `avatar_uploaded=True`
    # because the old signup code set that flag for ANY Google picture. That
    # flag was supposed to mean "user manually uploaded a custom photo" and
    # is now correctly named `custom_avatar_uploaded`. We backfill the new
    # field as False for Google users so their picture refreshes on next
    # login, and True for non-Google users who had genuinely uploaded.
    try:
        # Google users: was True only because of the bug → mark as NOT
        # custom-uploaded so future Google logins refresh the avatar.
        await db.users.update_many(
            {
                "google_id": {"$exists": True, "$ne": None},
                "custom_avatar_uploaded": {"$exists": False},
            },
            {"$set": {"custom_avatar_uploaded": False}},
        )
        # Non-Google users with avatar_uploaded=True → they used the explicit
        # /upload-avatar endpoint, so preserve that.
        await db.users.update_many(
            {
                "google_id": {"$in": [None]},
                "avatar_uploaded": True,
                "custom_avatar_uploaded": {"$exists": False},
            },
            {"$set": {"custom_avatar_uploaded": True}},
        )
        logger.info("✅ Avatar flag migration: custom_avatar_uploaded backfilled")
    except Exception as e:
        logger.error(f"❌ Avatar flag migration failed: {e}")

    # ── One-time backfill: telegram_mappings.first_activity_at ────────────
    # Legacy rows (created before this feature) don't have first_activity_at,
    # which made the admin TG-bot stats show first==last activity because the
    # endpoint fell back to updated_at. Backfill from updated_at once so the
    # UI shows a stable "first activity" from the moment we have data for.
    try:
        res = await db.telegram_mappings.update_many(
            {"first_activity_at": {"$exists": False}},
            [{"$set": {"first_activity_at": {"$ifNull": ["$updated_at", None]}}}],
        )
        if getattr(res, "modified_count", 0):
            logger.info(f"✅ telegram_mappings backfill: first_activity_at set on {res.modified_count} rows")
    except Exception as e:
        logger.error(f"❌ telegram_mappings first_activity_at backfill failed: {e}")

    # Test-user auto-seeding has been removed. Test accounts are never created
    # automatically on startup. Use `python -m scripts.seed_test_users` manually
    # if you need the QA accounts in a dev/preview environment.

    # ── Разовая починка при старте: вернуть в работу арендованные бизнесы ──
    # 0-го уровня, которые были ошибочно изъяты/остановлены (старым джобом
    # неактивности), но срок их 3-дневной аренды ещё не истёк. Снимает флаги
    # изъятия с бизнеса и его листинга и снова запускает производство.
    try:
        from zero_lease import restore_wrongly_seized_zero_leases
        _restored = await restore_wrongly_seized_zero_leases(db)
        if _restored:
            logger.info(f"✅ Восстановлено арендованных бизнесов 0-го уровня: {_restored}")
    except Exception as e:
        logger.error(f"❌ Восстановление арендованных бизнесов 0-го уровня не удалось: {e}")

    # ── Разовый бэкфилл 3-дневной аренды для бизнесов 0-го уровня, ──────────
    # купленных ДО введения аренды (у них нет expires_at, поэтому в «Мои
    # бизнесы» не показывался таймер). Проставляем срок аренды ОТ ТЕКУЩЕГО
    # момента (now + 3 дня) ТОЛЬКО тем, у кого expires_at отсутствует/пуст.
    # Операция идемпотентна: раз выставленный expires_at больше не трогается,
    # поэтому при каждом новом деплое аренда НЕ продлевается заново.
    try:
        from zero_lease import compute_expires_at
        _now_iso = datetime.now(timezone.utc).isoformat()
        _exp_iso = compute_expires_at()
        _backfilled = 0
        _cur = db.businesses.find({
            "level": 0,
            "is_zero_business": True,
            "is_trial": {"$ne": True},
            "$or": [{"expires_at": {"$exists": False}}, {"expires_at": None}],
        }, {"_id": 0, "id": 1, "plot_id": 1})
        async for _b in _cur:
            _bid = _b.get("id")
            if not _bid:
                continue
            await db.businesses.update_one(
                {"id": _bid, "$or": [{"expires_at": {"$exists": False}}, {"expires_at": None}]},
                {"$set": {"expires_at": _exp_iso, "zero_lease_backfilled_at": _now_iso}},
            )
            # Держим встроенную в участок копию бизнеса в согласованном виде.
            if _b.get("plot_id"):
                await db.plots.update_one(
                    {"id": _b["plot_id"]}, {"$set": {"business.expires_at": _exp_iso}}
                )
            else:
                await db.plots.update_many(
                    {"business_id": _bid}, {"$set": {"business.expires_at": _exp_iso}}
                )
            _backfilled += 1
        if _backfilled:
            logger.info(f"✅ Бэкфилл аренды 0-го уровня: expires_at проставлен {_backfilled} бизнесам (до {_exp_iso})")
    except Exception as e:
        logger.error(f"❌ Бэкфилл аренды для бизнесов 0-го уровня не удался: {e}")

    # ── Чистка устаревших флагов «изъятия» с листингов бизнесов 0-го уровня. ─
    # Арендованные бизнесы никогда не должны быть «изъятыми»: старый джоб
    # неактивности мог пометить их is_seized — снимаем эти флаги, чтобы они не
    # висели в админке и корректно обрабатывались при выкупе.
    try:
        _res = await db.land_listings.update_many(
            {"is_zero_business": True, "is_seized": True},
            {"$unset": {"is_seized": "", "seizure_reason": "",
                        "former_owner_id": "", "former_level": ""}},
        )
        if getattr(_res, "modified_count", 0):
            logger.info(f"✅ Снят флаг is_seized с {_res.modified_count} листингов бизнесов 0-го уровня")
    except Exception as e:
        logger.error(f"❌ Чистка флагов изъятия с листингов 0-го уровня не удалась: {e}")

    # Повторное восстановление после бэкфилла: теперь у ранее изъятых бизнесов
    # 0-го уровня есть expires_at, поэтому restore-джоб сможет вернуть их в работу.
    try:
        from zero_lease import restore_wrongly_seized_zero_leases as _restore2
        _r2 = await _restore2(db)
        if _r2:
            logger.info(f"✅ Повторно восстановлено арендованных бизнесов 0-го уровня после бэкфилла: {_r2}")
    except Exception as e:
        logger.error(f"❌ Повторное восстановление бизнесов 0-го уровня не удалось: {e}")


async def shutdown_db_client():
    """Cleanup on shutdown"""
    logger.info("🛑 Shutting down GRAM City Builder API...")
    
    await jobs.stop_supervising()
    load_watch.stop()
    await presence.stop(db)
    await bus.stop()

    # Stop payment monitor
    try:
        await stop_payment_monitor()
        logger.info("✅ Payment monitor stopped")
    except Exception as e:
        logger.error(f"❌ Error stopping payment monitor: {e}")
    
    # Close TON client
    try:
        await close_ton_client()
        logger.info("✅ GRAM client closed")
    except Exception as e:
        logger.error(f"❌ Error closing GRAM client: {e}")
    
    # Shutdown scheduler
    try:
        shutdown_scheduler()
        logger.info("✅ Scheduler stopped")
    except Exception as e:
        logger.error(f"❌ Error stopping scheduler: {e}")

    # Release the leader lock so the next-restarting worker grabs it instantly
    try:
        await _shutdown_leader()
    except Exception as e:
        logger.error(f"❌ Error releasing scheduler-leader lock: {e}")
    
    # Close MongoDB
    await client.close()
    logger.info("✅ MongoDB connection closed")
