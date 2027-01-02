"""Leaderboard endpoint. Split out of server.py (aggregate version)."""
import asyncio

from fastapi import APIRouter, Query

from core.ttl_cache import ready

KEEP_S = 20


# tx_type values that count as "trading activity" across all user businesses
TRADING_TX_TYPES = ["trade_resource", "market_purchase"]


async def _compute_trading_volumes(db, user_ids: list) -> dict:
    """
    Aggregate per-user trading volume (sum of buys + sells in TON) and trades
    count from the `transactions` collection, across ALL businesses owned by
    the user. A single trade contributes to both the buyer and the seller.

    Returns mapping: identifier (wallet_address or user.id) -> {volume, count}
    """
    pipeline = [
        {
            "$match": {
                "tx_type": {"$in": TRADING_TX_TYPES},
                "amount_ton": {"$gt": 0},
            }
        },
        {
            "$project": {
                "participants": ["$from_address", "$to_address"],
                "amount_ton": 1,
            }
        },
        {"$unwind": "$participants"},
        {"$match": {"participants": {"$nin": [None, ""]}}},
        {
            "$group": {
                "_id": "$participants",
                "trading_volume": {"$sum": "$amount_ton"},
                "trades_count": {"$sum": 1},
            }
        },
    ]
    agg = await db.transactions.aggregate(pipeline).to_list(10000)
    return {
        row["_id"]: {
            "trading_volume": round(row.get("trading_volume", 0), 4),
            "trades_count": int(row.get("trades_count", 0)),
        }
        for row in agg
    }


async def _compute_business_counts(db) -> dict:
    """Number of businesses each user owns, taken from the SAME source the
    admin panel uses (the `businesses` collection keyed by `owner`). `owner`
    may be a user id OR a wallet address, so we return counts keyed by both.
    Returns mapping: owner (id or wallet) -> count."""
    pipeline = [
        {"$match": {"owner": {"$nin": [None, ""]}}},
        {"$group": {"_id": "$owner", "count": {"$sum": 1}}},
    ]
    agg = await db.businesses.aggregate(pipeline).to_list(20000)
    return {row["_id"]: int(row.get("count", 0)) for row in agg}


async def _in_parts(cursor) -> list:
    """Reads a long list without holding up the other requests."""
    rows = []
    async for row in cursor:
        rows.append(row)
        if len(rows) % 1000 == 0:
            await asyncio.sleep(0)
    return rows


async def _all_players(db) -> list:
    """Every player with the numbers of all the tables (no avatars: they are big and only the shown rows need them)."""
    pipeline = [
        # Exclude B2B partners — they should not compete on the leaderboard.
        {"$match": {"b2b_is_partner": {"$ne": True}}},
        {
            "$project": {
                "_id": 0,
                "id": 1,
                "username": 1,
                "display_name": 1,
                "wallet_address": 1,
                "level": 1,
                # FULL balance = real (withdrawable) + bonus (in-game) TON,
                # matching the balance the admin panel shows for a player.
                "balance_ton": {
                    "$add": [
                        {"$ifNull": ["$balance_ton", 0]},
                        {"$ifNull": ["$bonus_balance", 0]},
                    ]
                },
                "total_income": {"$ifNull": ["$total_income", 0]},
                "total_turnover": {"$ifNull": ["$total_turnover", 0]},
                "plots_count": {"$size": {"$ifNull": ["$plots_owned", []]}},
            }
        }
    ]
    # Trading metrics (sum of trades by wallet_address OR id); business counts from the `businesses` collection
    # (same source as admin)
    users, volumes, biz_counts = await asyncio.gather(
        _in_parts(db.users.aggregate(pipeline, batchSize=1000)), _compute_trading_volumes(db, []), _compute_business_counts(db))
    for i, u in enumerate(users):
        if i % 2000 == 1999:
            await asyncio.sleep(0)          # other requests go on meanwhile
        tv, tc, bc = 0.0, 0, 0
        for k in (u.get("wallet_address"), u.get("id")):
            if not k:
                continue
            if k in volumes:
                tv += volumes[k]["trading_volume"]
                tc += volumes[k]["trades_count"]
            bc += biz_counts.get(k, 0)
        u["trading_volume"] = round(tv, 4)
        u["trades_count"] = tc
        u["businesses_count"] = bc
    return users


async def ranking(db, sort_field: str) -> list:
    """All players in the order of this table. Counted for everybody at once, every KEEP_S seconds (less often
    when there are so many players that it takes long)."""
    async def load():
        users = await ready("leaderboard:players", KEEP_S, lambda: _all_players(db), owner=db)
        return sorted(users, key=lambda u: u.get(sort_field, 0) or 0, reverse=True)
    return await ready(f"leaderboard:{sort_field}", KEEP_S, load, owner=db)


def create_leaderboard_router(db):
    router = APIRouter(prefix="/api", tags=["leaderboard"])

    @router.get("/leaderboard")
    async def get_leaderboard(
        sort_by: str = Query(
            "balance", pattern="^(balance|income|businesses|plots|trading)$"
        ),
        limit: int = Query(20, ge=1, le=100),
        me_id: str = Query(None),
    ):
        """Get top players ordered by chosen criterion.

        sort_by:
          - balance     : by FULL TON balance (real balance_ton + bonus_balance)
          - income      : by total_income
          - businesses  : by number of owned businesses
          - plots       : by number of owned plots
          - trading     : by total trading volume (sum of buys + sells across
                          ALL businesses) computed from transactions.
        """
        sort_field_map = {
            "balance": "balance_ton",
            "income": "total_income",
            "businesses": "businesses_count",
            "plots": "plots_count",
            "trading": "trading_volume",
        }
        users = await ranking(db, sort_field_map[sort_by])
        players = [{**u, "rank": i} for i, u in enumerate(users[:limit], 1)]

        # Resolve the current user's own row + rank (so the UI can show a pinned
        # "your position" bar when they're outside the visible top slice).
        me = None
        if me_id:
            for i, u in enumerate(users, 1):
                if u.get("id") == me_id or (u.get("wallet_address") and u.get("wallet_address") == me_id):
                    me = {**u, "rank": i}
                    break

        shown = players + ([me] if me else [])
        pictures = {u["id"]: u for u in await db.users.find(
            {"id": {"$in": [u["id"] for u in shown if u.get("id")]}}, {"_id": 0, "id": 1, "avatar": 1}).to_list(None)}
        for u in shown:
            if "avatar" in pictures.get(u.get("id"), {}):
                u["avatar"] = pictures[u["id"]]["avatar"]

        return {
            "players": players,
            "leaderboard": players,  # backward compat
            "sort_by": sort_by,
            "total": len(users),
            "me": me,
        }

    return router
