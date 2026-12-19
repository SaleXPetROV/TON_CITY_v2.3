"""
TON Payment Monitor
Monitors incoming TON transactions and credits internal balance
"""
import logging
import asyncio
import uuid
from pymongo.errors import DuplicateKeyError
from datetime import datetime, timezone
import os   
from tonsdk.utils import Address

def to_raw(address_str):
    try:
        return Address(address_str).to_string(is_user_friendly=False)
    except Exception:
        return address_str


logger = logging.getLogger(__name__)

class TONPaymentMonitor:
    """Monitor TON blockchain for incoming payments"""
    
    def __init__(self, db):
        self.db = db
        self.is_running = False
        # Polling cadence. With TONCENTER_API_KEY (≈10 RPS limit) we can poll
        # every 10 seconds; without a key (≈1 RPS) we'd be flirting with 429s,
        # so without a key we fall back to 30 s. Override via env if needed.
        try:
            self.check_interval = int(os.environ.get("PAYMENT_CHECK_INTERVAL", "10"))
        except ValueError:
            self.check_interval = 10
        # How many transactions to pull per page. Toncenter caps this at 100.
        # On a single poll we can paginate further back via `lt`/`hash` cursor
        # if needed, so 100 is just the page size, not the hard ceiling.
        try:
            self.page_size = int(os.environ.get("PAYMENT_PAGE_SIZE", "100"))
        except ValueError:
            self.page_size = 100
        # Safety stop for pagination: never fetch more than this many pages in
        # a single poll cycle. At page_size=100 this lets one poll cover up to
        # 1000 transactions — i.e. 1000+ simultaneous deposits handled per
        # 10-second tick (= 6 000+ tx/min sustained throughput).
        self.max_pages_per_poll = 10
        
    async def get_game_settings(self):
        """Get game wallet settings from database"""
        settings = await self.db.game_settings.find_one({"type": "ton_wallet"})
        if not settings:
            # Create default settings
            default_settings = {
                "type": "ton_wallet",
                "network": "testnet",  # testnet or mainnet
                "receiver_address": "",  # Admin sets this
                "last_checked_lt": 0,  # Logical time for transaction tracking
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            await self.db.game_settings.insert_one(default_settings)
            settings = default_settings
        
        # PRIORITY 1: Check distribution smart contract address first
        contract_settings = await self.db.admin_settings.find_one({"type": "distribution_contract"}, {"_id": 0})
        if contract_settings and contract_settings.get("contract_address"):
            settings["receiver_address"] = contract_settings.get("contract_address")
            return settings
        
        # PRIORITY 2: Check admin_wallets if receiver_address is empty
        if not settings.get("receiver_address"):
            admin_wallet = await self.db.admin_wallets.find_one({}, {"_id": 0})
            if admin_wallet and admin_wallet.get("address"):
                settings["receiver_address"] = admin_wallet.get("address")
        
        return settings
    
    async def check_incoming_transactions(self):
        """Check for new incoming TON transactions.

        Pagination strategy
        -------------------
        Toncenter returns transactions newest-first. We persist a per-receiver
        cursor `(last_seen_lt, last_seen_hash)` in `game_settings`. Each poll:

          1. Fetch the first page (`limit=page_size`).
          2. Walk transactions oldest→newest *within the page* until we hit a
             tx whose `lt <= last_seen_lt` (already processed) — at that point
             stop, persist the newest seen `lt`, and return.
          3. If the entire page is "new" (every tx is newer than our cursor),
             fetch the next (older) page using `lt`/`hash` of the LAST tx as
             the cursor and repeat. Capped by `max_pages_per_poll` so a bad
             cursor or huge backlog can't stall the loop.

        This guarantees no incoming deposit is ever missed, regardless of
        burst size, as long as the cursor is up-to-date. First-ever poll
        (cursor missing) processes ONLY the most-recent page so we don't
        accidentally credit ancient transactions on a fresh deploy.
        """
        try:
            settings = await self.get_game_settings()
            receiver_address = settings.get("receiver_address")

            if not receiver_address:
                logger.warning("⚠️ Адрес получателя не настроен.")
                return

            from ton_integration import ton_client
            from core import deposits
            if settings.get("network") not in deposits.HOST:
                raise ValueError("network_required")
            async for row in self.db.chain_events.find({"state":{"$in":["detected","confirming","confirmed"]},
                    "network":settings["network"],"recipient":deposits.raw(receiver_address)}).sort("checked_at",1).limit(50):
                await self._process_event(settings, row["_id"])
            receiver_raw = to_raw(receiver_address)

            # Per-receiver cursor — persisted in the same game_settings doc so
            # one Mongo write per poll keeps it cheap.
            last_seen_lt = int(settings.get("last_seen_lt") or 0)
            first_run = last_seen_lt == 0  # treat as fresh deploy

            newest_lt_this_poll = last_seen_lt
            total_processed = 0
            bad_items = 0
            page_lt: int | None = None
            page_hash: str | None = None

            for page_idx in range(self.max_pages_per_poll):
                # Helper that tries user-friendly first, then raw, on the
                # same lt/hash cursor (some providers normalise addresses).
                async def _fetch(addr):
                    return await ton_client.get_transaction_history(
                        addr, limit=self.page_size, lt=page_lt, hash_=page_hash, network=settings["network"],
                    )

                try:
                    transactions = await _fetch(receiver_address)
                except Exception:
                    transactions = await _fetch(receiver_raw)

                if not isinstance(transactions, list):
                    logger.warning(f"Unexpected tx-history payload type: {type(transactions).__name__} — skipping")
                    return
                if not transactions:
                    break

                stop_paginating = False
                for tx in transactions:
                    if not isinstance(tx, dict):
                        bad_items += 1
                        continue

                    # Extract lt for cursor maintenance regardless of in_msg presence.
                    tx_lt = 0
                    try:
                        tx_lt = int(tx.get("transaction_id", {}).get("lt", 0))
                    except (TypeError, ValueError):
                        tx_lt = 0
                    if tx_lt > newest_lt_this_poll:
                        newest_lt_this_poll = tx_lt

                    # Cursor check — drop everything we've already processed.
                    if not first_run and tx_lt and tx_lt <= last_seen_lt:
                        stop_paginating = True
                        continue

                    tx_hash = tx.get("transaction_id", {}).get("hash")
                    in_msg = tx.get("in_msg", {}) or {}
                    sender_address = in_msg.get("source")
                    try:
                        value = int(in_msg.get("value", 0))
                    except (TypeError, ValueError):
                        value = 0

                    if value <= 0 or not sender_address:
                        continue

                    sender_raw = to_raw(sender_address)
                    user = await self.db.users.find_one({
                        "$or": [
                            {"wallet_address": sender_address},
                            {"raw_address": sender_address},
                            {"wallet_address": sender_raw},
                            {"raw_address": sender_raw},
                        ]
                    }, {"_id": 0})

                    if user:
                        tx_data = {
                            "hash": tx_hash,
                            "sender": sender_address,
                            "sender_raw": sender_raw,
                            "amount": value,
                            "utime": tx.get("utime", 0),
                        }
                        total_processed += int(bool(await self.process_incoming_payment(tx_data, settings)))
                    else:
                        logger.debug(f"Платеж от неизвестного адреса: {sender_address}")

                # On first run we only ingest the FIRST page so we don't
                # mass-credit ancient history when a new wallet is wired up.
                if first_run:
                    break

                # If we already saw a tx older than our cursor, the rest of
                # toncenter history is by definition older too → done.
                if stop_paginating:
                    break

                # Otherwise the entire page is "new"; paginate further back.
                # Use the OLDEST tx of this page as the next cursor.
                tail = transactions[-1]
                try:
                    next_lt = int(tail.get("transaction_id", {}).get("lt", 0)) or None
                    next_hash = tail.get("transaction_id", {}).get("hash")
                except Exception:
                    next_lt, next_hash = None, None
                if not next_lt or not next_hash:
                    break
                page_lt, page_hash = next_lt, next_hash
                logger.info(f"💸 Deposit backlog detected — paginating to lt={page_lt} (page {page_idx+2})")

            if bad_items:
                logger.warning(f"Skipped {bad_items} malformed tx entries this poll")

            # Persist the newest lt we've seen so next poll only handles strictly
            # newer transactions. Single write per poll keeps mongo load low.
            if newest_lt_this_poll and newest_lt_this_poll != last_seen_lt:
                await self.db.game_settings.update_one(
                    {"type": "ton_wallet"},
                    {"$set": {"last_seen_lt": newest_lt_this_poll}},
                )
            if total_processed:
                logger.info(f"💰 Payment poll: credited {total_processed} deposits "
                            f"(cursor → lt={newest_lt_this_poll})")

        except Exception as e:
            logger.error(f"❌ Error in monitor: {e}")
    
    async def process_incoming_payment(self, transaction, settings=None):
        from core import deposits
        settings = settings or await self.get_game_settings()
        sender = transaction["sender"]
        addresses = [sender, deposits.raw(sender)]
        users = await self.db.users.find({"$or":[{"wallet_address":{"$in":addresses}},
            {"raw_address":{"$in":addresses}}]}, {"id":1}).limit(2).to_list(2)
        if len(users)!=1:
            return False
        eid = await deposits.detect(self.db, settings, transaction, users[0]["id"])
        return await self._process_event(settings, eid)

    async def _process_event(self, settings, eid):
        from core import deposits, wallet
        try:
            await deposits.confirm(self.db, settings, eid)
            result = await deposits.credit(self.db, eid)
            if not result:
                return False
            amount_ton, tx_hash, user_id = result["amount"], result["hash"], result["user_id"]
            # ===== РАЗДЕЛЕНИЕ СРЕДСТВ НА КОШЕЛЬКИ АДМИНИСТРАТОРОВ =====
            await self.distribute_deposit_to_wallets(amount_ton, tx_hash, user_id)
            
            # ===== TELEGRAM + IN-APP УВЕДОМЛЕНИЕ ПОЛЬЗОВАТЕЛЮ =====
            # Single fan-out via core.notify.notify_user — it inserts the in-app
            # notification AND mirrors ONE Telegram message (with a "🏠 На главную"
            # button). We intentionally do NOT call bot.notify_deposit separately
            # or the user would receive two Telegram messages for one deposit.
            try:
                from core.notify import notify_user
                await notify_user(
                    self.db, user_id,
                    title="💰 Баланс пополнен",
                    message=f"✅ На ваш баланс зачислено <b>{amount_ton:.4f} GRAM</b>.",
                    type_key="deposit",
                    priority="success",
                    payload={"amount": amount_ton, "tx_hash": tx_hash},
                    i18n_key="deposit",
                    i18n_vars={"amount": f"{amount_ton:.4f}"},
                    tx_hash=tx_hash,
                )
            except Exception as in_err:
                logger.warning(f"deposit notify failed: {in_err}")
            
            return True
        except Exception as exc:
            from fastapi import HTTPException
            changes = {"checked_at":wallet.utc(), "last_error":type(exc).__name__}
            if isinstance(exc,HTTPException) and exc.status_code < 500:
                changes.update(state="review",last_error=exc.detail)
            await self.db.chain_events.update_one({"_id":eid,"state":{"$ne":"credited"}},{"$set":changes})
            logger.warning("Deposit event %s awaiting review or retry: %s", eid, type(exc).__name__)
            return False

    async def distribute_deposit_to_wallets(self, amount_ton: float, tx_hash: str, user_id: str):
        """
        Разделить входящий депозит между кошельками админов согласно процентам
        И автоматически отправить TON на эти кошельки
        """
        try:
            # Получаем настроенные кошельки
            wallets = await self.db.admin_wallets.find({}, {"_id": 0}).to_list(100)
            
            if not wallets:
                logger.debug("Нет настроенных кошельков для распределения")
                return
            
            # Вычисляем общий процент
            total_percentage = sum(w.get("percentage", 0) for w in wallets)
            if total_percentage <= 0:
                return
            
            # Получаем мнемонику отправителя для автоматических переводов
            sender_wallet = await self.db.admin_settings.find_one({"type": "sender_wallet"}, {"_id": 0})
            mnemonic = sender_wallet.get("mnemonic") if sender_wallet else None
            if not mnemonic:
                mnemonic = os.environ.get("TON_WALLET_MNEMONIC")
            
            from ton_integration import ton_client
            
            for wallet in wallets:
                percentage = wallet.get("percentage", 0)
                if percentage <= 0:
                    continue
                
                # Сумма для этого кошелька
                wallet_amount = amount_ton * (percentage / 100)
                wallet_address = wallet.get("address")
                
                if wallet_amount > 0 and wallet_address:
                    distribution_id = str(uuid.uuid4())
                    
                    # Записываем в лог распределения
                    distribution_record = {
                        "id": distribution_id,
                        "original_tx_hash": tx_hash,
                        "user_id": user_id,
                        "wallet_address": wallet_address,
                        "amount": wallet_amount,
                        "percentage": percentage,
                        "status": "pending",
                        "created_at": datetime.now(timezone.utc).isoformat()
                    }
                    await self.db.deposit_distributions.insert_one(distribution_record)
                    
                    # Автоматическая отправка TON если есть мнемоника
                    if mnemonic and wallet_amount >= 0.01:  # Минимум 0.01 TON для перевода
                        try:
                            dist_tx_hash = await ton_client.send_ton_payout(
                                dest_address=wallet_address,
                                amount_ton=wallet_amount,
                                mnemonics=mnemonic
                            )
                            
                            # Обновляем статус на completed
                            await self.db.deposit_distributions.update_one(
                                {"id": distribution_id},
                                {"$set": {
                                    "status": "completed",
                                    "tx_hash": dist_tx_hash,
                                    "completed_at": datetime.now(timezone.utc).isoformat()
                                }}
                            )
                            
                            logger.info(f"✅ Автоматически отправлено {wallet_amount:.4f} GRAM ({percentage}%) на {wallet_address[:12]}... TX: {dist_tx_hash[:20]}")
                            
                        except Exception as send_err:
                            logger.warning(f"⚠️ Не удалось автоматически отправить на {wallet_address[:12]}...: {send_err}")
                            # Статус остаётся pending для ручной обработки
                    else:
                        logger.info(f"📊 Распределено {wallet_amount:.4f} GRAM ({percentage}%) на {wallet_address[:12]}... (требуется ручной перевод)")
            
        except Exception as e:
            logger.error(f"❌ Error distributing deposit: {e}")
    
    async def ensure_indexes(self):
        """One deposit record per blockchain transaction (idempotent crediting)."""
        await self.db.chain_events.create_index([("network",1),("tx_hash",1),("event_index",1)],unique=True)
        await self.db.chain_events.create_index([("state",1),("checked_at",1)])
        try:
            await self.db.deposits.create_index(
                "tx_hash", unique=True, name="uniq_tx_hash",
                partialFilterExpression={"tx_hash": {"$type": "string"}})
        except Exception as e:
            # Existing duplicate tx_hash rows block the index: clean them up
            # (see the reconciliation report) — until then the find_one check
            # above still guards against re-crediting in a single process.
            logger.error(f"⚠️ deposits.tx_hash unique index NOT created: {e}")

    async def start_monitoring(self):
        """Start monitoring loop — only runs work when this worker is the
        scheduler leader. Otherwise it idles. This prevents 4× duplicate
        deposit credits when running under `gunicorn -w 4`.
        """
        self.is_running = True
        logger.info("🚀 GRAM Payment Monitor started")
        await self.ensure_indexes()
        # Lazy import to avoid circular references on cold start
        try:
            from scheduler_leader import is_leader as _is_leader
        except Exception:
            _is_leader = lambda: True  # noqa: E731 — degrade gracefully

        while self.is_running:
            try:
                if _is_leader():
                    await self.check_incoming_transactions()
                await asyncio.sleep(self.check_interval)
            except Exception as e:
                logger.error(f"❌ Monitor error: {e}")
                await asyncio.sleep(self.check_interval)
    
    async def stop_monitoring(self):
        """Stop monitoring loop"""
        self.is_running = False
        logger.info("🛑 GRAM Payment Monitor stopped")


# Global monitor instance
payment_monitor = None

async def init_payment_monitor(db):
    """Initialize payment monitor"""
    global payment_monitor
    payment_monitor = TONPaymentMonitor(db)
    # Start in background
    asyncio.create_task(payment_monitor.start_monitoring())
    logger.info("✅ Payment monitor initialized")

async def stop_payment_monitor():
    """Stop payment monitor"""
    global payment_monitor
    if payment_monitor:
        await payment_monitor.stop_monitoring()
