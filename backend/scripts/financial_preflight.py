"""Read-only anomaly report. Run on a disconnected copy of the database."""
import argparse
import asyncio
import json
import math
import os
from collections import Counter
from pathlib import Path


async def findings(db):
    for name, fields in (
        ("users", ["balance_ton","bonus_balance","frozen_ton","frozen_city_for_tenders","tender_reserved_micro","resources"]),
        ("wallet_accounts",["available"]), ("wallet_reserves",["remaining_micro"]),
        ("market_orders",["escrow_ton","escrow_bonus_ton"]), ("credits",["remaining","paid"]),
        ("mm_inventory",["amount","cost_ton"])
    ):
        # the issue account is below zero by design: minus what the administration has given by hand
        skip = {"owner_type":{"$ne":"issue"}} if name=="wallet_accounts" else {}
        async for row in db[name].find(skip, {field:1 for field in fields}):
            values = {k:v for k,v in row.items() if k != "_id"}
            stock = values.pop("resources",None)
            if isinstance(stock,dict):
                values.update({"resources."+k:v for k,v in stock.items()})
            elif stock is not None:
                values["resources"] = stock
            for field,value in values.items():
                if value is None:
                    continue
                issue = None
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                    issue = "invalid_number"
                elif value < 0:
                    issue = "negative"
                if issue:
                    yield {"issue":issue, "collection":name, "document":str(row["_id"]), "field":field,
                           "amount":value if issue=="negative" else None}

    groups = [
        ("credits", {"status":{"$in":["active","overdue"]}}, ["collateral_business_id"]),
        ("partner_program_progress",{},["program_id","user_id","period_id"]),
        ("partner_program_progress",{"earning_id":{"$type":"string"}},["earning_id"]),
        ("business_config_overrides",{},["business_type"])
    ]
    for name, query, keys in groups:
        identity = {k:{"$ifNull":["$"+k,"lifetime" if k=="period_id" else None]} for k in keys}
        async for row in db[name].aggregate([{"$match":query},
            {"$group":{"_id":identity,"count":{"$sum":1},"first":{"$first":"$_id"}}},
            {"$match":{"count":{"$gt":1}}}],allowDiskUse=True):
            yield {"issue":"duplicate","collection":name,"fields":keys,
                   "first_document":str(row["first"]),"count":row["count"]}


async def main():
    from motor.motor_asyncio import AsyncIOMotorClient
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    client = AsyncIOMotorClient(os.environ["MONGO_URL"],serverSelectionTimeoutMS=5000)
    try:
        db = client[os.environ["DB_NAME"]]
        counts = Counter()
        if "users" not in await db.list_collection_names():
            raise RuntimeError("users collection is missing")
        with args.out.open("x", encoding="utf-8") as report:
            async for row in findings(db):
                counts[row["issue"]] += 1
                print(json.dumps(row,ensure_ascii=False),file=report)
        print(json.dumps(dict(counts)))
        return 2 if counts else 0
    finally:
        client.close()


if __name__=="__main__":
    raise SystemExit(asyncio.run(main()))
