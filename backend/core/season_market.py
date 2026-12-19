"""Rebuild the reversible trading portion of a season from settled receipts only."""
from collections import defaultdict, Counter
from decimal import Decimal
from core.dtutils import to_aware, utcnow
from core.market_price_reference import read_daily, table_city
from core.money import number
from core.referral_qualification import referring, relationship
from core.wallet import transact

CITY = "CITY_MARKET"


async def snapshot(db, season, tx):
    """Freeze the rate, date-specific price and related-party decision with the receipt."""
    if not season or not tx.get("paid_real"):
        return
    when = to_aware(tx["created_at"])
    if not to_aware(season["starts_at"]) <= when < to_aware(season["ends_at"]):
        return
    resource = tx["resource_type"]
    quote = ((await read_daily(db, when) or {}).get("prices") or {}).get(resource) or {}
    price = quote.get("price_city") or (await table_city(db)).get(resource)
    if not price:
        return
    user = await db.users.find_one({"id": tx["buyer_id"]})
    city = tx["seller_id"] == CITY
    seller = None if city else await db.users.find_one({"id": tx["seller_id"]})
    if not user or user.get("is_admin") or (not city and (not seller or seller.get("is_admin"))):
        return
    risk = None
    if seller:
        risk = await relationship(db, user, seller)
        if referring(user) == seller["id"] or referring(seller) == user["id"]:
            risk = "referral"
    def rate(side):
        cfg = (season.get("sources") or {}).get("market_" + side) or {}
        return cfg.get("rate", 0) if cfg.get("on") else 0
    tx["season_trade"] = {"season_id": season["id"], "price_city": price, "risk": risk,
                          "buy": rate("buy"), "sell": 0 if city else rate("sell")}


def components(edges):
    """Iterative Kosaraju: a directed edge inside one component is part of a cycle."""
    graph, reverse = defaultdict(set), defaultdict(set)
    for a, b in edges:
        graph[a].add(b)
        reverse[b].add(a)
    order, seen = [], set()
    for root in list(graph):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(graph[root]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                order.append(node)
                stack.pop()
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(graph[child])))
    group = {}
    for root in reversed(order):
        if root in group:
            continue
        group[root] = root
        todo = [root]
        while todo:
            for parent in reverse[todo.pop()]:
                if parent not in group:
                    group[parent] = root
                    todo.append(parent)
    return group


def cap(base, values):
    """Largest integral hundredths per peer with 10*cap <= total AFTER clipping."""
    lo, hi = 0, max(values, default=0)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if mid * 10 <= base + sum(min(x, mid) for x in values):
            lo = mid
        else:
            hi = mid - 1
    return lo


def scores(receipts, base):
    edges, candidates, seen, stats = set(), [], set(), Counter()
    for tx in receipts:
        a, b, ident = tx.get("buyer_id"), tx.get("seller_id"), tx.get("id")
        if not a or not b or not ident or ident in seen or tx.get("tx_type") != "market_purchase":
            continue
        seen.add(ident)
        if tx.get("status") != "completed" or any(tx.get(k) for k in ("refunded","reversed","chargeback","tutorial")):
            stats["cancelled"] += 1
            continue
        data = tx["season_trade"]
        if b != CITY:
            edges.add((a, b))
        if a == b or data.get("risk"):
            stats["linked"] += 1
            continue
        try:
            qty = tx["resource_amount"]
            real, bonus = number(tx["paid_real"]), number(tx["paid_bonus"])
            total, anchor = number(tx["amount_ton"]), number(data["price_city"])
            if (not real or not anchor or type(qty) is not int or qty <= 0
                    or abs(real + bonus - total) > Decimal("0.000001")):
                raise ValueError()
            if not 7 * anchor * qty <= total * 10000 <= 13 * anchor * qty:
                stats["price"] += 1
                continue
            buy, sell = (round(real * number(data[k]) * 100) for k in ("buy", "sell"))
        except (ValueError, KeyError, TypeError):
            stats["invalid"] += 1
            continue
        candidates.append((a, b, buy, sell, real))
    groups = components(edges)
    # [buy, sell, real spending], counted together in either direction.
    pairs = defaultdict(lambda: defaultdict(lambda: [0, 0, Decimal(0)]))
    for a, b, buy, sell, real in candidates:
        if b != CITY and groups[a] == groups[b]:
            stats["cycle"] += 1
            continue
        stats["eligible"] += 1
        if buy:
            pairs[a][b][0] += buy
            pairs[a][b][2] += real
        if sell and b != CITY:
            pairs[b][a][1] += sell
    result = {}
    for uid, peers in pairs.items():
        buy, sell, spent = peers.pop(CITY, (0, 0, Decimal(0)))
        limit = cap(base.get(uid, 0) + buy, [x + y for x, y, _ in peers.values()])
        for x, y, volume in peers.values():
            # Reverse edges have already been excluded, so only one direction remains.
            buy += min(x, limit)
            sell += min(y, limit)
            if x:
                spent += volume * min(x, limit) / x
            if x + y > limit:
                stats["limited"] += 1
        result[uid] = (buy, sell, round(float(spent), 9))
    return result, dict(stats)


async def rebuild(db, season):
    sid = season["id"]
    filt = {"season_trade.season_id": sid}
    if not await db.transactions.find_one(filt, {"_id": 1}) and not await db.season_points.find_one(
            {"season_id": sid, "market_v2": {"$exists": True}}, {"_id": 1}):
        return {}

    async def work(session):
        current = await db.seasons.find_one({"id": sid, "status": "published"}, session=session)
        if not current or current.get("payout_snapshot"):
            return {}
        receipts = await db.transactions.find(filt, {k: 1 for k in (
            "buyer_id", "seller_id", "id", "tx_type", "status", "refunded", "reversed", "chargeback",
            "tutorial", "season_trade", "resource_amount", "paid_real", "paid_bonus", "amount_ton"
        )}, session=session).to_list(None)
        rows = {r["user_id"]: r async for r in db.season_points.find({"season_id": sid}, session=session)}
        base = {uid: max(0, round(row["points"] * 100) - row.get("market_v2", {}).get("units", 0))
                for uid, row in rows.items()}
        totals, stats = scores(receipts, base)
        stamp = utcnow().isoformat()
        for uid in sorted(set(totals) | {u for u, r in rows.items() if r.get("market_v2")}):
            old = rows.get(uid, {}).get("market_v2", {})
            buy, sell, spent = totals.get(uid, (0, 0, 0))
            new = {"units": buy + sell, "buy": buy, "sell": sell, "spent": spent}
            if new == old or (not old and not new["units"]):
                continue
            await db.season_points.update_one({"season_id": sid, "user_id": uid}, {
                "$set": {"market_v2": new, "updated_at": stamp,
                         "points": (base.get(uid, 0) + buy + sell) / 100},
                "$setOnInsert": {"joined_at": stamp},
                "$inc": {"by_source.market_buy": (buy - old.get("buy", 0)) / 100,
                         "by_source.market_sell": (sell - old.get("sell", 0)) / 100,
                         "spent_real_ton": spent - old.get("spent", 0)}}, upsert=True, session=session)
        if stats != current.get("market_audit"):
            await db.seasons.update_one({"id": sid}, {"$set": {"market_audit": stats}}, session=session)
        return stats
    return await transact(db, work)
