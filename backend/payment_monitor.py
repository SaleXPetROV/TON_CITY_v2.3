"""
TON Payment Monitor
Monitors incoming TON transactions and credits internal balance
"""
import logging
import asyncio
import time
import uuid
from datetime import datetime, timezone
import os

from fastapi import HTTPException

from core import wallet

MIN_UNMATCHED_NANO = 10**8          # 0.1 TON: smaller transfers from unknown wallets are not remembered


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
        # Safety stop for pagination. A normal poll stops on its first page, where it meets the cursor; the deep
        # limit matters only after a long outage: 50 pages are 5000 missed transactions read in one go.
        self.max_pages_per_poll = 50
        self._last_call = float("-inf")
        self._last_status = (None, datetime.min.replace(tzinfo=timezone.utc))
        
    async def get_game_settings(self):
        """Network settings with the chain and the address that are really used (core.deposits)."""
        from core import deposits
        settings = await self.db.game_settings.find_one({"type": "ton_wallet"})
        if not settings:
            stamp = datetime.now(timezone.utc).isoformat()
            settings = {"type": "ton_wallet", "network": "mainnet", "receiver_address": "",
                        "created_at": stamp, "updated_at": stamp}
            await self.db.game_settings.insert_one(settings)
        return {**settings, "network": deposits.network_of(settings),
                "receiver_address": await deposits.deposit_address(self.db)}

    async def check_incoming_transactions(self, rescan_pages: int = 0):
        """One poll: retry unfinished events, read new transactions of every project address, match late links.

        Each address keeps its own cursor (the newest `lt` read so far) per network. The cursor moves only after the
        whole range down to it has been read: a failed request or a failed page leaves it where it was, so the next
        poll reads the same range again (crediting is idempotent). `rescan_pages` — read that many pages of history
        ignoring the cursor (admin «Проверить заново»); payments from before the update are only listed, never credited.
        """
        from core import deposits
        try:
            settings = await self.get_game_settings()
            addresses = await deposits.receivers(self.db)
            if not addresses:
                await self._status(settings, "receiver_not_configured")
                logger.warning("⚠️ Адрес получателя не настроен.")
                return {"credited": 0}
            credited, failed = 0, None
            for address in addresses:
                own = {**settings, "receiver_address": address}
                async for row in self.db.chain_events.find({"state": {"$in": ["detected", "confirming", "confirmed"]},
                        "by_admin": {"$ne": True}, "network": own["network"], "recipient": deposits.raw(address)}).sort("checked_at", 1).limit(50):
                    credited += int(bool(await self._process_event(own, row["_id"])))
                n, error = await self._poll_address(own, rescan_pages)
                credited += n
                failed = failed or error
            credited += await self._match_late_links(settings)
            await self._status(settings, failed)
            if credited:
                logger.info(f"💰 Payment poll: credited {credited} deposits")
            return {"credited": credited, "error": failed}
        except Exception as e:
            logger.error(f"❌ Error in monitor: {e}")
            return {"credited": 0, "error": type(e).__name__}

    async def _poll_address(self, settings, rescan_pages=0):
        """→ (credited, error). See check_incoming_transactions."""
        from core import deposits
        from ton_integration import ton_client
        address, network = settings["receiver_address"], settings["network"]
        cursor_id = f"{network}:{deposits.raw(address)}"
        doc = await self.db.deposit_cursors.find_one({"_id": cursor_id})
        if doc is None and network == "mainnet":
            # the single cursor of the previous version (it was written for the address of the network settings)
            legacy = await self.db.game_settings.find_one({"type": "ton_wallet"}) or {}
            same = legacy.get("receiver_address") and deposits.raw(legacy["receiver_address"]) == deposits.raw(address)
            doc = {"lt": int(legacy.get("last_seen_lt") or 0) if same and legacy.get("network") == "mainnet" else 0}
        seen = int((doc or {}).get("lt") or 0)
        first_run = seen == 0
        pages = rescan_pages or (1 if first_run else self.max_pages_per_poll)
        # a backlog deeper than one poll may read: go on from the page where the previous poll stopped
        gap = {} if rescan_pages else (doc or {}).get("gap") or {}
        newest, page_lt, page_hash = max(seen, int(gap.get("newest") or 0)), gap.get("lt"), gap.get("hash")
        credited, complete = 0, False

        for page in range(pages):
            if not os.environ.get("TONCENTER_API_KEY"):        # the free tier allows one request a second
                await asyncio.sleep(max(0, self._last_call + 1.1 - time.monotonic()))
                self._last_call = time.monotonic()
            rows = await ton_client.get_transaction_history(address, limit=self.page_size, lt=page_lt,
                                                            hash_=page_hash, network=network)
            if rows is None:
                return credited, "toncenter_unavailable"       # cursor untouched: the range is read again
            # the page after the first starts with the transaction the previous one ended with
            fresh = [tx for tx in rows if (tx.get("transaction_id") or {}).get("hash") != page_hash or not page_hash]
            for tx in fresh:
                tid = tx.get("transaction_id") or {}
                lt = int(tid.get("lt") or 0)
                newest = max(newest, lt)
                if not first_run and lt and lt <= seen:
                    complete = True                            # everything above the cursor has been read
                    if not rescan_pages:
                        continue
                message = tx.get("in_msg") or {}
                value = int(message.get("value") or 0)
                if value <= 0 or not message.get("source"):
                    continue
                try:
                    credited += int(bool(await self.process_incoming_payment(
                        {"hash": tid.get("hash"), "sender": message["source"], "amount": value,
                         "utime": tx.get("utime", 0)}, settings)))
                except HTTPException as exc:
                    if exc.status_code >= 500:                 # our own trouble, not the transaction's: the cursor
                        return credited, str(exc.detail)       # stays, the next poll reads the same range again
                    # one odd transaction must never hold up everybody else's deposits
                    logger.warning("Deposit %s skipped: %s", tid.get("hash"), exc.detail)
            if not fresh:
                complete = True
            if not fresh or complete and not rescan_pages:
                break
            tail = rows[-1].get("transaction_id") or {}
            page_lt, page_hash = tail.get("lt"), tail.get("hash")
        if complete or first_run:
            if newest > seen or gap:
                await self.db.deposit_cursors.update_one({"_id": cursor_id}, {"$max": {"lt": newest}, "$unset": {"gap": ""}},
                                                         upsert=True)
        elif not rescan_pages:
            logger.warning("Deposit backlog of %s is deeper than %s pages: the next poll goes on", cursor_id, pages)
            await self.db.deposit_cursors.update_one({"_id": cursor_id}, {"$set": {
                "lt": seen, "gap": {"lt": page_lt, "hash": page_hash, "newest": newest}}}, upsert=True)
        return credited, None

    async def process_incoming_payment(self, transaction, settings=None):
        from core import deposits
        settings = settings or await self.get_game_settings()
        settled = await deposits.settled_before_update(self.db, transaction["utime"])
        h = deposits.canonical(transaction["hash"])
        eid = wallet.key("ton_in", settings["network"], h, 0)
        if (await self.db.chain_events.find_one({"_id": eid, "$or": [{"state": {"$in": ["credited", "review"]}},
                                                                     {"by_admin": True}]}, {"_id": 1})
                or await deposits.booked(self.db, h)):
            return False
        uid = await deposits.owner_of(self.db, transaction["sender"])
        if not uid or settled:                                 # settled: kept for the admin to see, never credited
            await self._remember_unmatched(transaction, settings, h, not settled)
            return False
        eid = await deposits.detect(self.db, settings, transaction, uid)
        return await self._process_event(settings, eid)

    async def _remember_unmatched(self, transaction, settings, h, live):
        """A payment from a wallet no account has linked: kept and shown to the admin instead of being lost."""
        from core import deposits
        if int(transaction["amount"]) < MIN_UNMATCHED_NANO:
            return                                             # dust and advertising transfers
        await self.db.unmatched_deposits.update_one(
            {"_id": wallet.key("ton_in", settings["network"], h, 0)},
            {"$setOnInsert": {"tx_hash": h, "network": settings["network"], "sender": deposits.raw(transaction["sender"]),
                              "recipient": deposits.raw(settings["receiver_address"]),
                              "nano": int(transaction["amount"]), "utime": int(transaction["utime"]),
                              "live": bool(live), "state": "open", "created_at": wallet.utc()}}, upsert=True)

    async def _match_late_links(self, settings):
        """The player linked the wallet (ton_proof) after paying: credit what it sent since the update. Rows take turns
        (the longest unchecked first), so old ones are never crowded out by transfers from strangers."""
        from core import deposits
        credited = 0
        rows = await self.db.unmatched_deposits.find({"state": "open", "live": True, "network": settings["network"]}
                                                     ).sort("checked_at", 1).limit(200).to_list(200)
        if rows:
            await self.db.unmatched_deposits.update_many({"_id": {"$in": [r["_id"] for r in rows]}},
                                                         {"$set": {"checked_at": wallet.utc()}})
        for row in rows:
            uid = await deposits.owner_of(self.db, row["sender"])
            if not uid:
                continue
            own = {**settings, "receiver_address": row["recipient"]}
            try:
                eid = await deposits.detect(self.db, own, {"hash": row["tx_hash"], "sender": row["sender"],
                                                           "amount": row["nano"], "utime": row["utime"]}, uid)
                await self.db.chain_events.update_one({"_id": eid}, {"$set": {"late_link": True}})
                await self.db.unmatched_deposits.update_one({"_id": row["_id"]}, {"$set": {"state": "matched", "user_id": uid}})
                credited += int(bool(await self._process_event(own, eid)))
            except HTTPException as exc:
                logger.warning("Unmatched deposit %s: %s", row["tx_hash"], exc.detail)
        return credited

    async def _status(self, settings, error):
        """Last state of the monitor for the admin panel (written on a change or once a minute)."""
        now = datetime.now(timezone.utc)
        if error == self._last_status[0] and (now - self._last_status[1]).total_seconds() < 60:
            return
        self._last_status = (error, now)
        fields = {"checked_at": now.isoformat(), "error": error, "network": settings["network"],
                  "receiver": settings["receiver_address"]}
        if not error:
            fields["ok_at"] = now.isoformat()
        await self.db.system_status.update_one({"_id": "deposit_monitor"}, {"$set": fields}, upsert=True)

    async def _process_event(self, settings, eid):
        from core import deposits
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
            changes = {"checked_at":wallet.utc(), "last_error":getattr(exc,"detail",None) or type(exc).__name__}
            if isinstance(exc,HTTPException) and exc.status_code < 500:
                changes.update(state="review")
            await self.db.chain_events.update_one({"_id":eid,"state":{"$ne":"credited"}},{"$set":changes})
            logger.warning("Deposit event %s awaiting review or retry: %s", eid, changes["last_error"])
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
            
            for target in wallets:
                percentage = target.get("percentage", 0)
                if percentage <= 0:
                    continue
                
                # Сумма для этого кошелька
                wallet_amount = amount_ton * (percentage / 100)
                wallet_address = target.get("address")
                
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
        from core import deposits
        await deposits.open_books(self.db)
        await self.db.chain_events.create_index([("network",1),("tx_hash",1),("event_index",1)],unique=True)
        await self.db.chain_events.create_index([("state",1),("checked_at",1)])
        await self.db.unmatched_deposits.create_index([("state",1),("live",1),("checked_at",1)])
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
