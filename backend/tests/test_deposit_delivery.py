"""A paid top-up reaches the balance: the chain, the address, the cursor, the wallet link, and the admin's manual tools.
No external calls: a local replica set (GRAM_TEST_MONGO) and recorded Toncenter shapes."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from test_payment_deposits import RECIPIENT, SENDER, candidate, evidence
from test_wallet_commands import balanced, isolated
from core import adjustments, deposits, wallet
from payment_monitor import TONPaymentMonitor

OTHER = "0:" + "ef" * 32


def row(n, sender=SENDER, grams=None):
    """One element of Toncenter v2 getTransactions."""
    c = candidate(n)
    return {"transaction_id": {"lt": str(1000 + n), "hash": c["hash"]}, "utime": c["utime"],
            "in_msg": {"source": sender, "value": str(c["amount"] if grams is None else grams)}}


async def stand(db, monkeypatch, rows, **game):
    """`rows` — the chain history, newest first; the monitor pages through it like through Toncenter."""
    import core.notify
    import ton_integration
    chain = {"rows": rows, "down": False, "networks": [], "addresses": []}

    async def history(address, limit=20, lt=None, hash_=None, network="mainnet"):
        chain["networks"].append(network)
        chain["addresses"].append(deposits.raw(address))
        if chain["down"] or (lt and chain.get("down_deep")):
            return None
        if deposits.raw(address) != chain.get("address", RECIPIENT):
            return []
        start = next((i for i, r in enumerate(chain["rows"]) if r["transaction_id"]["hash"] == hash_), 0)
        return chain["rows"][start:start + limit]

    async def proof(network, h):
        n = int(h, 16)
        tx = evidence(n)
        src = next(r for r in chain["rows"] if r["transaction_id"]["hash"] == h)["in_msg"]
        tx["account"] = tx["in_msg"]["destination"] = chain.get("address", RECIPIENT)
        tx["in_msg"].update(source=src["source"], value=src["value"])
        tx.update(chain.get("patch") or {})
        return tx, 100

    monkeypatch.setattr(ton_integration.ton_client, "get_transaction_history", history)
    monkeypatch.setattr(deposits, "evidence", proof)
    monkeypatch.setattr(core.notify, "notify_user", AsyncMock())
    monkeypatch.setenv("TONCENTER_API_KEY", "test")
    await db.game_settings.insert_one({"type": "ton_wallet", "network": "mainnet", "receiver_address": RECIPIENT, **game})
    mon = TONPaymentMonitor(db)
    mon.distribute_deposit_to_wallets = AsyncMock()
    await mon.ensure_indexes()
    return mon, chain


async def balance(db, uid="p"):
    return (await db.users.find_one({"id": uid}))["balance_ton"]


async def player(db, **fields):
    await db.users.insert_one({"id": "p", "balance_ton": 0, "raw_address": SENDER, **fields})


def test_saved_testnet_does_not_hide_real_payments(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)], network="testnet")
        await player(db)
        await mon.check_incoming_transactions()
        assert set(chain["networks"]) == {"mainnet"} and await balance(db) == 1
        monkeypatch.setenv("TON_ALLOW_TESTNET", "1")
        assert (await mon.get_game_settings())["network"] == "testnet"
    isolated(run)


def test_the_address_players_see_is_the_one_watched(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        await db.admin_wallets.insert_one({"id": "w", "address": OTHER, "percentage": 0})
        chain["address"] = OTHER                      # players are shown OTHER and pay there
        await player(db)
        assert await deposits.deposit_address(db) == OTHER
        await mon.check_incoming_transactions()
        assert set(chain["addresses"]) == {OTHER, RECIPIENT} and await balance(db) == 1
    isolated(run)


@pytest.mark.parametrize("bounce,credited", [(None, 1), ({"type": "ok"}, 0)])
def test_receiver_wallet_not_deployed_yet(monkeypatch, bounce, credited):
    """Mainnet shape: compute phase skipped, aborted=true; the coins stay unless there is a bounce phase."""
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        desc = {"aborted": True, "credit_ph": {"credit": str(10**9)}, "compute_ph": {"skipped": True, "reason": "no_state"}}
        chain["patch"] = {"description": {**desc, **({"bounce": bounce} if bounce else {})}}
        await player(db)
        await mon.check_incoming_transactions()
        assert await balance(db) == credited
    isolated(run)


def test_payment_before_linking_arrives_after_linking_once(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1, OTHER)])
        await db.users.insert_one({"id": "p", "balance_ton": 0})
        await mon.check_incoming_transactions()                     # the first read sets the cursor
        chain["rows"] = [row(2), *chain["rows"]]
        await mon.check_incoming_transactions()
        assert await balance(db) == 0
        assert (await db.unmatched_deposits.find_one({"sender": SENDER}))["live"] is True
        await db.users.update_one({"id": "p"}, {"$set": {"raw_address": SENDER, "wallet_linked_at": wallet.utc()}})
        for _ in range(3):
            await mon.check_incoming_transactions()
        assert await balance(db) == 2
        assert await db.deposits.count_documents({}) == 1
    isolated(run)


def test_history_is_never_credited_by_linking(monkeypatch):
    """A payment from before the update belongs to the past: linking the wallet does not credit it."""
    async def run(db):
        await db.system_status.update_one({"_id": "deposit_cutoff"}, {"$set": {"utime": candidate(1)["utime"] + 1}})
        mon, _ = await stand(db, monkeypatch, [row(1)])
        await mon.check_incoming_transactions()
        await player(db, wallet_linked_at=wallet.utc())
        await mon.check_incoming_transactions()
        await mon.check_incoming_transactions(rescan_pages=10)
        assert await balance(db) == 0
    isolated(run)


def test_failed_read_does_not_skip_payments(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        mon.page_size = 2
        await player(db)
        await mon.check_incoming_transactions()
        chain["rows"] = [row(n) for n in (6, 5, 4, 3, 2, 1)]
        chain["down_deep"] = True                                   # page 1 is read, page 2 answers 429
        assert (await mon.check_incoming_transactions())["error"] == "toncenter_unavailable"
        assert (await db.system_status.find_one({"_id": "deposit_monitor"}))["error"] == "toncenter_unavailable"
        chain["down_deep"] = False
        await mon.check_incoming_transactions()
        assert await balance(db) == sum(range(1, 7))
        assert await db.deposits.count_documents({}) == 6
    isolated(run)


def test_odd_transaction_does_not_block_the_next_ones(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        await player(db)
        await mon.check_incoming_transactions()
        broken = row(3)
        broken["utime"] = 0
        chain["rows"] = [broken, row(2), row(1)]
        await mon.check_incoming_transactions()
        assert await balance(db) == 3
    isolated(run)


def test_our_own_trouble_does_not_move_the_cursor_past_a_payment(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        await player(db)
        await mon.check_incoming_transactions()
        chain["rows"] = [row(3), row(2), row(1)]
        line = await db.system_status.find_one_and_delete({"_id": "deposit_cutoff"})
        assert (await mon.check_incoming_transactions())["error"] == "deposit_cutoff_missing"
        assert await balance(db) == 1
        await db.system_status.insert_one(line)
        await mon.check_incoming_transactions()
        assert await balance(db) == 1 + 2 + 3
    isolated(run)


def test_user_friendly_wallet_without_raw_address_is_found(monkeypatch):
    async def run(db):
        mon, _ = await stand(db, monkeypatch, [row(1)])
        await db.users.insert_one({"id": "p", "balance_ton": 0, "wallet_address": deposits.address_forms(SENDER)[1]})
        await mon.check_incoming_transactions()
        assert await balance(db) == 1
    isolated(run)


def test_one_admin_credits_a_stuck_payment_once(monkeypatch):
    from server_parts import server

    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        monkeypatch.setattr(server, "db", db)
        await player(db, wallet_linked_at=wallet.utc())             # linked after the payment → needs the admin
        await mon.check_incoming_transactions()
        assert await balance(db) == 0
        check = await server.admin_deposits_check(None)
        assert [(i["reason"], i["user_id"], i["amount"]) for i in check["items"]] == [("deposit_predates_link", "p", 1)]
        assert check["transactions"] and check["same_address"]
        admin = SimpleNamespace(id="boss")
        body = {"ticket": "dep1", "reason": "credited by support", "delta": 999}
        receipt = await server.admin_manual_credit_deposit(candidate(1)["hash"], body, admin)
        assert receipt["status"] == "completed" and await balance(db) == 1
        with pytest.raises(HTTPException) as exc:
            await server.admin_manual_credit_deposit(candidate(1)["hash"], {**body, "ticket": "dep2"}, admin)
        assert exc.value.detail == "deposit_processed"
        await mon.check_incoming_transactions(rescan_pages=10)
        assert await balance(db) == 1 and not (await server.admin_deposits_check(None))["items"]
    isolated(run)


def test_one_admin_changes_any_balance_at_once(monkeypatch):
    async def run(db):
        await db.users.insert_one({"id": "p", "balance_ton": 1.0, "bonus_balance": 0.0, "resources": {"energy": 5}})

        async def change(ticket, asset, delta, actor="boss"):
            return await adjustments.apply(db, actor, "p", {"ticket": ticket, "asset": asset, "delta": delta,
                                                            "reason": "owner's correction"})
        r = await change("a", "real", 2.5)
        assert (r["status"], r["before"], r["after"]) == ("completed", 1.0, 3.5)
        assert await change("a", "real", 2.5) == r                  # a repeated click changes nothing
        await change("b", "bonus", 7)
        await change("c", "real", -3)
        await change("d", "energy", 10)
        u = await db.users.find_one({"id": "p"})
        assert (u["balance_ton"], u["bonus_balance"], u["resources"]["energy"]) == (0.5, 7, 15)
        issued = await db.wallet_accounts.find_one({"account": adjustments.ISSUE, "asset": "real"})
        assert issued["available"] == 500_000                       # −2.5 + 3: minus what was given, net
        with pytest.raises(HTTPException):
            await change("e", "real", -100)                         # never below zero
        assert not await db.admin_adjustments.find_one({"ticket": "e"})   # a refused change leaves nothing to approve
        from scripts.financial_preflight import findings
        assert not [f async for f in findings(db) if f["issue"] == "negative"]
        with pytest.raises(HTTPException) as exc:
            await change("f", "real", 1, actor="p")
        assert exc.value.detail == "self_adjustment"
        assert await db.admin_logs.count_documents({"approver": "boss"}) == 4
        await balanced(db)
    isolated(run)


def test_founder_payout_still_needs_two_admins(monkeypatch):
    async def run(db):
        await db.users.insert_one({"id": "p", "balance_ton": 0})
        r = await adjustments.apply(db, "boss", "p", {"ticket": "q", "asset": "real", "delta": 5,
                                                      "reason": "quarterly yield"}, "founder_payout", "fp")
        assert r["status"] == "pending"
        with pytest.raises(HTTPException) as exc:
            await adjustments.approve(db, "boss", r["id"])
        assert exc.value.detail == "second_admin_required"
    isolated(run)


def test_nothing_paid_before_the_update_is_ever_credited(monkeypatch):
    """The owner settled the old payments by hand: the update must not pay them again in any way."""
    import time

    from server_parts import server

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await db.system_status.delete_one({"_id": "deposit_cutoff"})
        await player(db)
        # what the old version left behind: a payment it refused, one it never finished, a request for a second admin
        for n, state in ((1, "review"), (2, "confirming")):
            await deposits.detect(db, {"network": "mainnet", "receiver_address": RECIPIENT}, candidate(n), "p")
            await db.chain_events.update_one({"tx_hash": candidate(n)["hash"]},
                                             {"$set": {"state": state, "last_error": "chain_event_mismatch"}})
        old = await adjustments.propose(db, "boss", "p", {"ticket": "old", "asset": "real", "delta": 50,
                                                          "reason": "waiting for the second"})
        mon, chain = await stand(db, monkeypatch, [row(3), row(2), row(1)])      # first start of the new version
        line = (await db.system_status.find_one({"_id": "deposit_cutoff"}))["utime"]
        assert abs(line - time.time()) < 60
        for pages in (0, 0, 10):
            await mon.check_incoming_transactions(rescan_pages=pages)
        admin = SimpleNamespace(id="boss")
        for n in (1, 2, 3):
            with pytest.raises(HTTPException) as exc:
                await server.admin_manual_credit_deposit(candidate(n)["hash"], {"ticket": f"t{n}", "reason": "credit again"}, admin)
            assert exc.value.detail == "settled_before_update"
        with pytest.raises(HTTPException) as exc:
            await adjustments.approve(db, "boss", old["id"])
        assert exc.value.detail == "ticket_closed"
        assert await balance(db) == 0 and await db.deposits.count_documents({}) == 0
        items = (await server.admin_deposits_check(None))["items"]
        assert sorted(i["amount"] for i in items) == [1, 2, 3] and all(i["before_update"] for i in items)
        # a restart does not move the line, and the next real payment is credited
        await mon.ensure_indexes()
        assert (await db.system_status.find_one({"_id": "deposit_cutoff"}))["utime"] == line
        monkeypatch.setattr(deposits, "evidence", _proof_at(line + 5))
        fresh = row(4)
        fresh["utime"] = line + 5
        chain["rows"] = [fresh, *chain["rows"]]
        await mon.check_incoming_transactions()
        assert await balance(db) == 4
    isolated(run)


def _proof_at(utime):
    async def proof(network, h):
        return {**evidence(int(h, 16)), "now": utime}, 100
    return proof


def test_payment_of_an_unlinked_wallet_found_by_the_first_read_waits_for_the_link(monkeypatch):
    """The first payment to a new address (no cursor yet), or one a rescan saw first, is not history."""
    async def run(db):
        mon, _ = await stand(db, monkeypatch, [row(1)])
        await mon.check_incoming_transactions()
        # transfers from strangers do not crowd it out
        await db.unmatched_deposits.insert_many([
            {"_id": f"s{i}", "tx_hash": f"s{i}", "network": "mainnet", "sender": OTHER, "recipient": RECIPIENT,
             "nano": 10**9, "utime": 2 * 10**9 + i, "live": True, "state": "open"} for i in range(250)])
        await player(db, wallet_linked_at=wallet.utc())
        for _ in range(3):
            await mon.check_incoming_transactions()
        assert await balance(db) == 1 and await db.deposits.count_documents({}) == 1
    isolated(run)


def test_backlog_deeper_than_one_poll_is_read_to_the_end(monkeypatch):
    async def run(db):
        mon, chain = await stand(db, monkeypatch, [row(1)])
        mon.page_size, mon.max_pages_per_poll = 3, 2
        await player(db)
        await mon.check_incoming_transactions()
        chain["rows"] = [row(n) for n in range(12, 0, -1)]
        await mon.check_incoming_transactions(rescan_pages=1)        # a shallow look does not move the cursor
        for _ in range(4):
            await mon.check_incoming_transactions()
            chain["rows"] = [row(13), *chain["rows"]] if len(chain["rows"]) == 12 else chain["rows"]
        assert await balance(db) == sum(range(1, 14))
        assert "gap" not in await db.deposit_cursors.find_one({})
    isolated(run)


def test_admin_credits_an_amount_with_nine_decimals_and_two_admins_mode_works(monkeypatch):
    from server_parts import server

    async def run(db):
        mon, _ = await stand(db, monkeypatch, [row(1, grams=1234567891)])
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setenv("ADMIN_TWO_PERSON", "1")
        await player(db, wallet_linked_at=wallet.utc())
        await mon.check_incoming_transactions()
        r = await server.admin_manual_credit_deposit(candidate(1)["hash"], {"ticket": "dep1", "reason": "by support"},
                                                     SimpleNamespace(id="boss"))
        assert r["status"] == "pending"
        for pages in (0, 5):
            await mon.check_incoming_transactions(rescan_pages=pages)   # the monitor leaves the event to the second admin
        assert await balance(db) == 0
        assert (await server.admin_deposits_check(None))["items"][0]["reason"] == "second_admin"
        await adjustments.approve(db, "second", r["id"])
        assert abs(await balance(db) - 1.234567891) < 1e-12
    isolated(run)
