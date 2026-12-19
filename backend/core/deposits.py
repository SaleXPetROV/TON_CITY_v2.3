"""Native TON only. Poll candidates are hints. Final evidence is fetched separately."""
import base64
import os
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from tonsdk.utils import Address

from core import atomic, wallet
from core.money import number

HOST = {"mainnet": "https://toncenter.com", "testnet": "https://testnet.toncenter.com"}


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


def validate(event, settings, tx, height):
    message = tx.get("in_msg") or {}
    if (settings.get("network") not in HOST or event["network"] != settings["network"]
            or settings.get("jetton_master") or event.get("jetton_master")
            or event.get("asset") != "TON" or event["event_index"] != 0
            or canonical(tx["hash"]) != event["tx_hash"] or tx.get("emulated") is not False
            or (tx.get("description") or {}).get("aborted") is not False or message.get("bounced") is not False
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
        if review and (review["operator"]==review["approver"] or review["hash"]!=event["tx_hash"]
                       or event["nano"] > int(number(os.getenv("MANUAL_DEPOSIT_LIMIT","10"))*10**9)):
            raise HTTPException(403,"manual_deposit_forbidden")
        user = await store.users.find_one({"id":event["user_id"]})
        if not user or raw(user.get("raw_address") or user.get("wallet_address"))!=event["sender"]:
            raise HTTPException(409,"wallet_changed")
        if user.get("wallet_linked_at"):
            linked = datetime.fromisoformat(user["wallet_linked_at"].replace("Z","+00:00"))
            if linked.timestamp()>event["utime"]:
                raise HTTPException(409,"deposit_predates_link")
        h = event["tx_hash"]
        b64 = base64.b64encode(bytes.fromhex(h)).decode()
        aliases = [h,h.upper(),b64,b64.rstrip("="),b64.replace("+","-").replace("/","_")]
        aliases.append(aliases[-1].rstrip("="))
        if (await store.deposits.find_one({"tx_hash":{"$in":aliases}})
                or await store.transactions.find_one({"tx_type":"deposit","blockchain_hash":{"$in":aliases}})):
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
        await store.admin_stats.update_one({"type":"treasury"},{"$inc":{"total_deposits":amount,"deposits_count":1}},upsert=True)
        await store.chain_events.update_one({"_id":eid,"state":"crediting"},{"$set":{"state":"credited","credited_at":stamp}})
        return {"event_id":eid,"amount":amount,"user_id":user["id"],"hash":h}
    return await atomic.run(db,work)
