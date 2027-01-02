"""Native TON only. Poll candidates are hints. Final evidence is fetched separately."""
import base64
import os
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from tonsdk.utils import Address

from core import atomic, treasury, wallet
from core.money import number

HOST = {"mainnet": "https://toncenter.com", "testnet": "https://testnet.toncenter.com"}


# The chain clock and ours differ a little; a payment made right after linking must not look older than the link.
LINK_CLOCK_SLACK_S = 600


def testnet_allowed():
    return os.getenv("TON_ALLOW_TESTNET", "").strip().lower() in ("1", "true", "yes")


def network_of(settings):
    """The chain deposits are read from. Testnet coins are free, so they count only on a server that was explicitly
    started as a test stand (TON_ALLOW_TESTNET=1). A saved «testnet» (the old default of the settings) is mainnet
    everywhere else: otherwise the monitor watches the wrong chain and real payments are never credited."""
    return "testnet" if (settings or {}).get("network") == "testnet" and testnet_allowed() else "mainnet"


async def open_books(db):
    """The line between the two versions, drawn once: the first start of this one. The owner has settled every older
    payment by hand, so a payment made before the line is never credited again — not by the monitor, not by a rescan,
    not by a button — and balance requests left from before it are closed. → unix time of the line."""
    stamp = datetime.now(timezone.utc)
    done = await db.system_status.update_one({"_id":"deposit_cutoff"},
        {"$setOnInsert":{"utime":int(stamp.timestamp()),"at":stamp.isoformat()}},upsert=True)
    row = await db.system_status.find_one({"_id":"deposit_cutoff"})
    if done.upserted_id or not row.get("requests_closed"):
        await db.admin_adjustments.update_many({"status":"pending","created_at":{"$lt":row["at"]}},
            {"$set":{"status":"cancelled","cancel_reason":"before_update"}})
        await db.system_status.update_one({"_id":"deposit_cutoff"},{"$set":{"requests_closed":True}})
    return row["utime"]


async def settled_before_update(store, utime):
    """Paid before the line of open_books. No line yet → nothing may be credited."""
    row = await store.system_status.find_one({"_id":"deposit_cutoff"})
    if not row:
        raise HTTPException(503,"deposit_cutoff_missing")
    return int(utime) < row["utime"]


def hash_forms(h):
    """Every spelling of one transaction hash that older records may hold."""
    b64 = base64.b64encode(bytes.fromhex(h)).decode()
    url = b64.replace("+","-").replace("/","_")
    return [h, h.upper(), b64, b64.rstrip("="), url, url.rstrip("=")]


async def booked(store, h):
    """The transaction already has a deposit or a history record (made by any version of the game)."""
    forms = hash_forms(h)
    return bool(await store.deposits.find_one({"tx_hash":{"$in":forms}})
                or await store.transactions.find_one({"tx_type":"deposit","blockchain_hash":{"$in":forms}}))


async def deposit_address(db):
    """The one answer to «where do players pay»: the app shows it (/api/config) and the monitor watches it."""
    contract = await db.admin_settings.find_one({"type":"distribution_contract"}) or {}
    if contract.get("contract_address"):
        return contract["contract_address"]
    admin_wallet = await db.admin_wallets.find_one({}) or {}
    if admin_wallet.get("address"):
        return admin_wallet["address"]
    game = await db.game_settings.find_one({"type":"ton_wallet"}) or {}
    return game.get("receiver_address") or game.get("receiver_address_display") or ""


async def receivers(db):
    """Every project address a player may have paid to: the shown one first, then the address of the network settings
    (until this version the monitor watched that one even when players were shown another)."""
    game = await db.game_settings.find_one({"type":"ton_wallet"}) or {}
    out = []
    for address in (await deposit_address(db), game.get("receiver_address")):
        try:
            if address and raw(address) not in [raw(a) for a in out]:
                out.append(address)
        except HTTPException:
            continue
    return out


def address_forms(value):
    """One wallet in every spelling a player's record may hold (raw, UQ…, EQ…)."""
    a = Address(raw(value))
    return [raw(value), *(a.to_string(True, safe, bounce) for safe in (True, False) for bounce in (False, True))]


async def owner_of(db, sender):
    """Id of the only account with this wallet, or None."""
    forms = address_forms(sender)
    rows = await db.users.find({"$or":[{"raw_address":{"$in":forms}},{"wallet_address":{"$in":forms}}]},
                               {"id":1}).limit(2).to_list(2)
    return rows[0]["id"] if len(rows)==1 else None


def raw(value):
    try:
        return Address(value).to_string(is_user_friendly=False).lower()
    except Exception as exc:
        raise HTTPException(422, "invalid_chain_address") from exc


def canonical(value):
    try:
        data = bytes.fromhex(value) if len(value)==64 else base64.b64decode(value+"="*(-len(value)%4), altchars=b"-_",validate=True)
        if len(data)!=32:
            raise ValueError()
        return data.hex()
    except Exception as exc:
        raise HTTPException(422, "invalid_transaction_hash") from exc


async def evidence(network, tx_hash):
    headers = {"X-API-Key":os.environ["TONCENTER_API_KEY"]} if os.getenv("TONCENTER_API_KEY") else {}
    async with httpx.AsyncClient(base_url=HOST[network]+"/api/v3/",headers=headers,timeout=12) as api:
        rows = (await api.get("transactions",params={"hash":tx_hash})).raise_for_status().json()["transactions"]
        if len(rows)!=1:
            raise HTTPException(503,"chain_transaction_unavailable")
        head = (await api.get("masterchainInfo")).raise_for_status().json()["last"]
        return rows[0], int(head["seqno"])


def funds_kept(tx):
    """The coins stayed on the receiver. «aborted» alone is not a refund: a transfer to a wallet that has not been
    deployed yet (or that runs no code for it) is aborted in the compute phase, and the money is still credited.
    The money goes back only when the transaction has a bounce phase."""
    d = tx.get("description") or {}
    if d.get("aborted") is False:
        return True
    return (d.get("aborted") is True and not d.get("bounce")
            and str((d.get("credit_ph") or {}).get("credit")) == str((tx.get("in_msg") or {}).get("value")))


def validate(event, settings, tx, height):
    message = tx.get("in_msg") or {}
    if (settings.get("network") not in HOST or event["network"] != settings["network"]
            or settings.get("jetton_master") or event.get("jetton_master")
            or event.get("asset") != "TON" or event["event_index"] != 0
            or canonical(tx["hash"]) != event["tx_hash"] or tx.get("emulated") is not False
            or not funds_kept(tx) or message.get("bounced") is not False
            or raw(settings["receiver_address"]) != event["recipient"]
            or raw(message.get("destination")) != event["recipient"] or raw(tx["account"]) != event["recipient"]
            or raw(message.get("source")) != event["sender"] or int(message["value"]) != event["nano"]
            or event["nano"] <= 0 or int(tx["now"]) != event["utime"]):
        raise HTTPException(409,"chain_event_mismatch")
    block = int(tx.get("mc_block_seqno") or 0)
    if block <= 0 or height-block+1 < max(2, int(settings.get("min_confirmations",2))):
        raise HTTPException(503,"awaiting_confirmations")
    return {"mc_block": block, "confirmed_height":height}


async def detect(db, settings, candidate, uid):
    network = settings.get("network")
    if network not in HOST or candidate.get("jetton_master") or settings.get("jetton_master"):
        raise HTTPException(409,"unsupported_deposit_asset_or_network")
    h = canonical(candidate["hash"])
    event_id = wallet.key("ton_in",network,h,0)
    event = {"_id":event_id, "tx_hash":h, "network":network, "asset":"TON", "event_index":0,
             "sender":raw(candidate["sender"]), "recipient":raw(settings["receiver_address"]),
             "user_id":uid,"nano":int(candidate["amount"]), "utime":int(candidate["utime"])}
    if not event["utime"] or event["nano"]<=0:
        raise HTTPException(409,"invalid_deposit")
    try:
        await db.chain_events.insert_one({**event,"state":"detected","created_at":wallet.utc()})
    except DuplicateKeyError:
        old = await db.chain_events.find_one({"_id":event_id})
        if not old or any(old.get(k)!=v for k,v in event.items()):
            raise HTTPException(409,"deposit_reference_conflict")
    return event_id


async def confirm(db, settings, eid):
    await db.chain_events.update_one({"_id":eid,"state":"detected"},{"$set":{"state":"confirming"}})
    event = await db.chain_events.find_one({"_id":eid})
    if not event or event["state"]!="confirming":
        return
    tx, head = await evidence(event["network"],event["tx_hash"])
    proof = validate(event,settings,tx,head)
    await db.chain_events.update_one({"_id":eid,"state":"confirming"},
            {"$set":{"state":"confirmed","confirmed_at":wallet.utc(),**proof}})


async def credit(db, eid, review=None):
    async def work(store):
        event = await store.chain_events.find_one_and_update({"_id":eid, "state":"confirmed"},
            {"$set":{"state":"crediting"}})
        if not event:
            return None
        if (event.get("network") not in HOST or event.get("asset") != "TON"
                or event.get("event_index") != 0 or event.get("jetton_master")
                or not event.get("mc_block") or event.get("confirmed_height", 0) <= event["mc_block"]
                or event.get("nano", 0) <= 0
                or eid != wallet.key("ton_in", event["network"], event["tx_hash"], 0)):
            raise HTTPException(409, "unverified_deposit")
        if await settled_before_update(store, event["utime"]):
            raise HTTPException(409, "settled_before_update")
        from core.adjustments import two_person
        if review and ((two_person() and review["operator"]==review["approver"]) or review["hash"]!=event["tx_hash"]
                       or event["nano"] > int(number(os.getenv("MANUAL_DEPOSIT_LIMIT","10"))*10**9)):
            raise HTTPException(403,"manual_deposit_forbidden")
        user = await store.users.find_one({"id":event["user_id"]})
        if not user or raw(user.get("raw_address") or user.get("wallet_address"))!=event["sender"]:
            raise HTTPException(409,"wallet_changed")
        # Paid before the wallet was linked: an admin decides, except for a payment the monitor itself saw arrive
        # from a wallet nobody had linked (late_link) — linking proves the ownership, and it is credited once.
        if user.get("wallet_linked_at") and not review and not event.get("late_link"):
            linked = datetime.fromisoformat(user["wallet_linked_at"].replace("Z","+00:00"))
            if linked.timestamp()-LINK_CLOCK_SLACK_S>event["utime"]:
                raise HTTPException(409,"deposit_predates_link")
        h = event["tx_hash"]
        if await booked(store, h):
            raise HTTPException(409,"historical_deposit_requires_audit")
        stamp = wallet.utc()
        amount = event["nano"]/1e9
        kind = "manual_deposit_reconciliation" if review else "deposit"
        await store.deposits.insert_one({"_id":eid,"id":eid,"event_id":eid,"user_id":user["id"],
            "amount_ton":amount,"tx_hash":h,"status":"completed","created_at":stamp,"credited_at":stamp,
            "network":event["network"],"wallet_address":user.get("wallet_address"),"review":review})
        await store.users.update_one({"_id":user["_id"]},{"$inc":{"balance_ton":amount,"total_deposited":amount},
            "$set":{"last_deposit_processed_at":stamp}})
        await store.transactions.insert_one({"_id":eid,"id":eid,"tx_type":"deposit","type":"deposit",
            "source":kind,"user_id":user["id"],"amount":amount,"amount_ton":amount,"blockchain_hash":h,
            "from_address":event["sender"],"to_address":event["recipient"],"deposit_id":eid,
            "status":"completed","created_at":stamp,"completed_at":stamp})
        await store.platform_ledger.insert_one({"_id":eid,"id":eid,"ref":eid,"kind":kind,"dir":"in",
            "external":True,"ton":amount,"real_ton":amount,"user_id":user["id"],"created_at":stamp,
            "day":stamp[:10],"review":review})
        await treasury.add(store, {"total_deposits":amount,"deposits_count":1})
        await store.chain_events.update_one({"_id":eid,"state":"crediting"},{"$set":{"state":"credited","credited_at":stamp}})
        return {"event_id":eid,"amount":amount,"user_id":user["id"],"hash":h}
    return await atomic.run(db,work)


async def reopen_for_review(db, settings, h):
    """An admin credits a payment by hand: prove it on the chain again and return the confirmed event.
    Works for every payment that did not reach the balance, whatever step it stopped at."""
    tx, head = await evidence(settings["network"], h)
    if await settled_before_update(db, tx["now"]):
        raise HTTPException(409,"settled_before_update")
    event = await db.chain_events.find_one({"network":settings["network"],"tx_hash":h,"event_index":0})
    if event and event["state"] in ("credited","crediting"):
        raise HTTPException(409,"deposit_processed")
    if await booked(db, h):
        raise HTTPException(409,"deposit_processed")
    message = tx.get("in_msg") or {}
    if not message.get("source"):
        raise HTTPException(409,"chain_event_mismatch")
    sender = raw(message["source"])
    uid = await owner_of(db, sender)
    if not uid:
        raise HTTPException(409,"sender_wallet_not_linked")
    if not event:
        eid = await detect(db, settings, {"hash":h,"sender":sender,"amount":int(message["value"]),"utime":int(tx["now"])},
                           uid)
        event = await db.chain_events.find_one({"_id":eid})
    elif event["user_id"]!=uid:
        raise HTTPException(409,"wallet_changed")
    proof = validate(event,settings,tx,head)
    await db.chain_events.update_one({"_id":event["_id"],"state":{"$in":["detected","confirming","confirmed","review"]}},
            {"$set":{"state":"confirmed","confirmed_at":wallet.utc(),"by_admin":True,**proof}})   # the monitor leaves it alone
    await db.unmatched_deposits.update_one({"_id":event["_id"]},{"$set":{"state":"matched","user_id":uid}})
    return await db.chain_events.find_one({"_id":event["_id"]})
