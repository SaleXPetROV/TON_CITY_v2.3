"""«Игры» — the Arcade games and the «Сортировщик» in ONE place, with the rewards of the mini-games. No promotion:
the games work whenever the admin has switched «Игры» on (admin → «Аркада», the main switch = arcade.enabled).

WEEKLY RATING of a game = the player's BEST single rated game of the week (a game played with an attempt; the
Sorter has no attempts — every game is rated). Places 1–5 get $CITY on the BONUS balance on Monday 00:00 MSK; place N
is paid only when the week has at least 2×N players; of two prize winners on one device only the higher one is paid
(the prize goes down the list). A free game («Тренировка», no attempt left) is not rated: when it beats the player's
record of the week the app offers to rate it for `record_price_city` $CITY (arcade settings, default 200) within
15 minutes — the purchased record keeps the time it was PLAYED (ties: earlier wins) and gives no XP / chest.

Every game gives (minigame_rewards.py): points of the game's WEEKLY rating, threshold rewards of that game (for points
of the week / for the record), puzzles, boosters, NFT — and, only when the admin switches `game_chests_enabled` on (off
by default: the player's guide has 9 games without the Sorter and without chests), a chest for a good game (the daily
chest limit is shared by all games). The Sorter is listed only with `sorter_enabled` (off by default too). Every game has its own list of leaders and prizes (scores of different games can't be compared):
board = `w<monday MSK>:<game>`; when the week ends (Monday 00:00 MSK) the prizes of every board are given once
(finalize_weeks, every 10 minutes). Arcade games also keep their City Pass XP unlocked by ads (arcade.py).

  GET /api/games/config                 {button_enabled} — the side button «Игры» on «Бизнесы»
  GET /api/games/hub                    the «Игры» page: week, chests today, every game with my points / place / record
  GET /api/minigames/leaderboard?game=  list of leaders of one game this week (minigames.py)
  GET /api/minigames/rewards/me?game=   rewards of one game + shared chests / puzzles (minigame_rewards_routes.py)

Admin (one tab «Аркада»): `game_prizes` {game: prizes of its weekly list of leaders} (the Sorter keeps
`leaderboard_prizes`), `arcade_chest_score` {game: score of one game for a chest; 0 = «score for max XP»}.
"""
from __future__ import annotations

import copy
import logging
from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends

import minigame_rewards as mr

logger = logging.getLogger(__name__)

# the top five of the week in every game — $CITY on the bonus balance (the admin can change the amounts per game)
DEFAULT_ARCADE_PRIZES = [{"from": 1, "to": 1, "kind": "city", "city": 1000.0},
                         {"from": 2, "to": 2, "kind": "city", "city": 600.0},
                         {"from": 3, "to": 3, "kind": "city", "city": 400.0},
                         {"from": 4, "to": 4, "kind": "city", "city": 250.0},
                         {"from": 5, "to": 5, "kind": "city", "city": 150.0}]
RECORD_OFFER_MIN = 15


def arcade_games() -> List[str]:
    import arcade
    return list(arcade.GAMES)


def all_games() -> List[str]:
    return ["sorter", *arcade_games()]


def week_id(now=None) -> str:
    """The current rating week: «w» + the Monday (MSK) it started on."""
    from core.timeutil import msk_now, MSK
    d = (now.astimezone(MSK) if now else msk_now()).date()
    return "w" + (d - timedelta(days=d.weekday())).isoformat()


def week_ends_at(now=None) -> str:
    from datetime import datetime
    from core.timeutil import MSK
    monday = datetime.fromisoformat(week_id(now)[1:]).replace(tzinfo=MSK)
    return (monday + timedelta(days=7)).isoformat()


def board_id(game: str, week: Optional[str] = None) -> str:
    return f"{week or week_id()}:{game}"


def prizes_for(cfg: Dict[str, Any], game: str) -> List[Dict[str, Any]]:
    """The week's prizes of a game: $CITY for places 1–5 only (older settings with other kinds are ignored)."""
    if game == "sorter":
        return mr.weekly_prizes(cfg.get("leaderboard_prizes") or [])
    per = cfg.get("arcade_prizes") or {}
    return mr.weekly_prizes(list(per[game]) if game in per else copy.deepcopy(DEFAULT_ARCADE_PRIZES))


def chest_score(cfg: Dict[str, Any], arcade_cfg: Dict[str, Any], game: str) -> int:
    v = int((cfg.get("arcade_chest_score") or {}).get(game) or 0)
    return v if v > 0 else int(((arcade_cfg.get("games") or {}).get(game) or {}).get("target_score") or 1000)


async def games_on(db) -> bool:
    """The main switch «Игры» (admin → «Аркада»): the button on «Бизнесы», the page and every game."""
    import arcade
    return bool((await arcade.get_config(db)).get("enabled"))


async def sorter_on(db, cfg: Optional[Dict[str, Any]] = None) -> bool:
    import minigames as mg
    cfg = cfg or await mg.get_config(db)
    return bool(cfg.get("sorter_enabled")) and await games_on(db)


def chests_on(cfg: Dict[str, Any]) -> bool:
    """A chest for a good Arcade game (minigames settings `game_chests_enabled`, off by default — the guide has none)."""
    return bool(cfg.get("game_chests_enabled"))


async def my_board(db, uid: str, bid: str) -> Dict[str, Any]:
    """My record of the week in one game and my place (`points` = that record, the field name is kept for the app)."""
    mine = await db.minigame_points.find_one({"campaign_id": bid, "user_id": uid}, {"_id": 0})
    pts = int((mine or {}).get("best") or 0)
    if pts <= 0:
        return {"points": 0, "place": None}
    ahead = await db.minigame_points.count_documents({"campaign_id": bid, "best": {"$gt": pts}})
    ties = await db.minigame_points.count_documents({"campaign_id": bid, "best": pts,
                                                     "best_at": {"$lt": (mine or {}).get("best_at") or ""}})
    return {"points": pts, "place": ahead + ties + 1}


# ───────────────────────────── record of a free game ─────────────────────────────
async def make_record_offer(db, uid: str, game: str, score: int, session_id: str) -> Optional[Dict[str, Any]]:
    """A free game beat the player's record of the week → an offer to rate it for `record_price_city` $CITY.
    One open offer per player and game: a better free game replaces it, a worse one leaves it."""
    import uuid
    from datetime import datetime, timezone
    import arcade
    price = int((await arcade.get_config(db)).get("record_price_city") or 0)
    score = int(score or 0)
    bid = board_id(game)
    if price <= 0 or score <= 0 or score <= await mr.week_best(db, uid, bid):
        return None
    now_iso = mr._iso()
    old = await db.arcade_record_offers.find_one({"user_id": uid, "game": game, "status": "pending",
                                                  "expires_at": {"$gt": now_iso}}, {"_id": 0})
    if old and int(old["score"]) >= score:
        return None
    if old:
        await db.arcade_record_offers.update_one({"id": old["id"], "status": "pending"}, {"$set": {"status": "superseded"}})
    exp = datetime.now(timezone.utc) + timedelta(minutes=RECORD_OFFER_MIN)
    exp = min(exp, datetime.fromisoformat(week_ends_at()))
    doc = {"id": str(uuid.uuid4()), "user_id": uid, "game": game, "board": bid, "session_id": session_id, "score": score,
           "price_city": price, "played_at": now_iso, "status": "pending", "created_at": now_iso,
           "expires_at": exp.astimezone(timezone.utc).isoformat()}
    await db.arcade_record_offers.insert_one(dict(doc))
    doc["current_best"] = await mr.week_best(db, uid, bid)
    return doc


def _pub_offer(o: Dict[str, Any]) -> Dict[str, Any]:
    return {k: o.get(k) for k in ("id", "game", "score", "price_city", "status", "expires_at", "current_best")}


async def accept_record_offer(db, uid: str, oid: str) -> Dict[str, Any]:
    """Pay `price_city` (bonus first, then the real balance) and rate the free game in the week's list of leaders."""
    import uuid
    from fastapi import HTTPException
    from core.balance import debit_user_split
    o = await db.arcade_record_offers.find_one_and_update(
        {"id": oid, "user_id": uid, "status": "pending", "expires_at": {"$gt": mr._iso()}}, {"$set": {"status": "paying"}})
    if not o:
        raise HTTPException(status_code=409, detail="record_offer_closed")
    if o["board"] != board_id(o["game"]) or int(o["score"]) <= await mr.week_best(db, uid, o["board"]):
        await db.arcade_record_offers.update_one({"id": oid}, {"$set": {"status": "obsolete"}})
        raise HTTPException(status_code=409, detail="record_not_better")
    ton = float(o["price_city"]) / 1000.0
    paid = await debit_user_split(db, {"id": uid}, ton)
    if not paid.get("ok"):
        await db.arcade_record_offers.update_one({"id": oid, "status": "paying"}, {"$set": {"status": "pending"}})
        have = (float(paid.get("bonus_balance") or 0) + float(paid.get("balance_ton") or 0)) * 1000
        raise HTTPException(status_code=402, detail={"code": "insufficient", "missing": round(max(0.0, o["price_city"] - have), 2)})
    try:
        best = await mr.set_best(db, uid, o["board"], int(o["score"]), at=o.get("played_at"))
    except Exception as e:                                   # never keep the money without the record
        logger.warning(f"record offer {oid}: {e}")
        await db.users.update_one({"id": uid}, {"$inc": {"bonus_balance": paid["from_bonus"], "balance_ton": paid["from_real"]}})
        await db.arcade_record_offers.update_one({"id": oid}, {"$set": {"status": "pending"}})
        raise HTTPException(status_code=500, detail="record_failed")
    now = mr._iso()
    await db.arcade_record_offers.update_one({"id": oid}, {"$set": {"status": "done", "paid_at": now,
                                                                   "from_bonus": paid["from_bonus"], "from_real": paid["from_real"]}})
    await db.transactions.insert_one({"id": str(uuid.uuid4()), "tx_type": "arcade_record_buy", "type": "arcade_record_buy",
                                      "user_id": uid, "amount": -ton, "amount_ton": ton, "game": o["game"], "score": int(o["score"]),
                                      "from_bonus": paid["from_bonus"], "from_real": paid["from_real"],
                                      "description": f"Record {o['score']} rated ({o['game']})", "status": "completed",
                                      "created_at": now, "completed_at": now})
    try:
        import ledger as _ledger
        await _ledger.record(db, "arcade_record", ton, real_ton=paid["from_real"], user_id=uid, ref=oid,
                             note=f"{o['game']}: {o['score']}")
    except Exception as e:
        logger.warning(f"record offer ledger: {e}")
    return {"ok": True, "best": best, "place": (await my_board(db, uid, o["board"]))["place"],
            "from_bonus_city": round(paid["from_bonus"] * 1000, 2), "from_real_city": round(paid["from_real"] * 1000, 2)}


async def decline_record_offer(db, uid: str, oid: str) -> Dict[str, Any]:
    await db.arcade_record_offers.update_one({"id": oid, "user_id": uid, "status": "pending"}, {"$set": {"status": "declined"}})
    return {"ok": True}


async def on_arcade_finish(db, uid: str, game: str, score: int, session_id: str, ok: bool, preview: bool,
                           reward: Optional[Dict[str, Any]] = None, free: bool = False) -> Dict[str, Any]:
    """Mini-games rewards for one finished Arcade game (called by arcade.py after the anti-cheat check).
    The chest of a good game is NOT given here: it waits for the last ad of the game's XP reward
    (`reward` = arcade_rewards doc) — chest_after_ads. Ads off → the reward is done at once → the chest now."""
    import arcade
    import minigames as mg
    out: Dict[str, Any] = {"counted": False, "campaign_points": 0, "chest": None, "opened_chests": [], "new_rewards": []}
    if preview or not ok or score <= 0:
        return out
    if free:                                  # «Тренировка»: not rated — only the offer to rate a new record
        offer = await make_record_offer(db, uid, game, int(score), session_id)
        out["record_offer"] = _pub_offer(offer) if offer else None
        out["week_best"] = await mr.week_best(db, uid, board_id(game))
        return out
    try:   # «Сегодня»: the Arcade goals — the daily goals a player without a business can do too
        import quests as _quests
        _quests.fire(uid, "arcade_play", 1, unique=f"arcade:{session_id}")
    except Exception as e:
        logger.debug(f"arcade quest event: {e}")
    cfg = await mg.get_config(db)
    best, new_best = await mr.update_game_best(db, uid, game, int(score))
    bid = board_id(game)
    pts = await mr.add_points(db, uid, bid, int(score))          # activity (threshold rewards «points of the week»)
    await mr.set_best(db, uid, bid, int(score))                  # the week's record → the list of leaders
    new = await mr.check_thresholds(db, uid, bid, pts, best, notify="app", game=game)
    nft: Dict[str, Any] = {}
    try:
        import game_nfts
        nft = await game_nfts.after_game(db, uid, game, int(score))
    except Exception as e:
        logger.warning(f"game nft after game: {e}")
    need = chest_score(cfg, await arcade.get_config(db), game)
    chest: Optional[Dict[str, Any]]
    if not chests_on(cfg):
        chest = None                                                           # no chests (the guide has none)
    elif score < need:
        chest: Dict[str, Any] = {"given": False, "reason": "low_score"}
    elif reward and reward.get("status") == "done":
        chest = await give_game_chest(db, uid, game, session_id, cfg)          # no ads to watch → at once
    elif reward:
        await db.arcade_rewards.update_one({"id": reward["id"], "chest": {"$exists": False}},
                                           {"$set": {"chest": {"state": "pending", "game": game, "score": int(score)}}})
        chest = {"given": False, "reason": "watch_ads", "pending": True, "reward_id": reward["id"]}
    else:
        import ads as _ads
        if _ads.ads_active(await _ads.get_config(db)):
            chest = {"given": False, "reason": "no_reward"}                    # a game without XP (free round) has no ads
        else:
            chest = await give_game_chest(db, uid, game, session_id, cfg)
    if chest is not None:
        chest["chests_today"] = await mr.chests_today(db, uid)
        chest["chests_per_day"] = int(cfg.get("chests_per_day") or 0)
        chest["min_score"] = need
    out.update(counted=True, campaign_points=pts, best_score=best, new_best=new_best, chest=chest,
               week_best=await mr.week_best(db, uid, bid),
               place=(await my_board(db, uid, bid))["place"],
               opened_chests=([chest["chest"]] if (chest or {}).get("chest") else []) + [n["chest"] for n in new if n.get("chest")],
               new_rewards=[{"id": n["reward"]["id"], "type": n["reward"]["type"], "name": n["reward"]["name"],
                             "name_i18n": n["reward"].get("name_i18n")} for n in new],
               total_points=nft.get("total_points"), nft_enabled=bool(nft.get("enabled")) and chests_on(cfg))
    return out


async def give_game_chest(db, uid: str, game: str, session_id: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The chest of a good game (daily limit of minigame_rewards) + with NFT on — a piece of the game's NFT in it."""
    import minigames as mg
    cfg = cfg or await mg.get_config(db)
    chest = await mr.game_chest(db, uid, session_id, 99, cfg, notify="app")   # «stars» are the Sorter's: the score decided
    try:
        import game_nfts
        await game_nfts.chest_piece(db, uid, game, chest)
    except Exception as e:
        logger.warning(f"game nft chest piece: {e}")
    return chest


async def chest_after_ads(db, rw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Every ad of the reward watched → the chest that waited for it (once: claimed atomically)."""
    ch = rw.get("chest") or {}
    if ch.get("state") != "pending" or rw.get("preview"):
        return None
    import minigames as mg
    if not (await games_on(db) and chests_on(await mg.get_config(db))):
        off = {"state": "none", "game": ch.get("game"), "reason": "chests_off"}      # switched off since that game
        res = await db.arcade_rewards.update_one({"id": rw["id"], "chest.state": "pending"}, {"$set": {"chest": off}})
        return off if res.modified_count else None
    res = await db.arcade_rewards.update_one({"id": rw["id"], "chest.state": "pending"}, {"$set": {"chest.state": "giving"}})
    if not res.modified_count:
        return None
    try:
        chest = await give_game_chest(db, rw["user_id"], ch.get("game") or rw.get("game"), rw.get("session_id") or rw["id"])
    except Exception as e:
        logger.warning(f"chest after ads: {e}")
        await db.arcade_rewards.update_one({"id": rw["id"]}, {"$set": {"chest.state": "pending"}})
        return None
    pub = {"state": "given" if chest.get("given") else "none", "game": ch.get("game"), "reason": chest.get("reason"),
           "chest": chest.get("chest"), "nft_piece": chest.get("nft_piece"),
           "chests_today": chest.get("chests_today"), "chests_per_day": chest.get("chests_per_day")}
    await db.arcade_rewards.update_one({"id": rw["id"]}, {"$set": {"chest": pub}})
    return pub


async def finalize_weeks(db, now=None) -> Dict[str, int]:
    """When a week is over (Monday 00:00 MSK): the prizes of every game's list of leaders — scheduled every 10 minutes.

    Safe to run any number of times and to be cut in the middle:
      • every prize is claimed by its own record `mg_week_payouts {id: "<week>:<game>:<place>"}` (unique) BEFORE it is
        paid, so a prize is never paid twice; a run that stopped half-way is finished by the next run;
      • the week's record `mg_campaigns {id: "week:<w>"}` gets `finished_at` only when every game is done; it also keeps
        the report: per game the players, the top 10 by the record and what was paid (admin «Отчёт по неделям»)."""
    import minigames as mg
    from pymongo.errors import DuplicateKeyError
    cur = week_id(now)
    weeks = sorted({str(c).split(":", 1)[0] for c in await db.minigame_points.distinct("campaign_id")
                    if str(c).startswith("w") and ":" in str(c)})
    awarded = 0
    cfg = await mg.get_config(db)
    try:
        await db.mg_week_payouts.create_index("id", unique=True)
    except Exception as e:
        logger.debug(f"week payouts index: {e}")
    for w in weeks:
        if w >= cur:
            continue
        rec = await db.mg_campaigns.find_one({"id": f"week:{w}"}, {"_id": 0, "finished_at": 1})
        if rec and rec.get("finished_at"):
            continue
        await db.mg_campaigns.update_one({"id": f"week:{w}"},
                                         {"$setOnInsert": {"id": f"week:{w}", "week": w, "started_at": _now_iso()}}, upsert=True)
        report: Dict[str, Any] = {}
        for g in all_games():
            bid = board_id(g, w)
            players = await db.minigame_points.count_documents({"campaign_id": bid, "best": {"$gt": 0}})
            top = (await mr.leaderboard(db, bid, limit=10, prizes=[]))["rows"]
            wins = await week_payouts(db, cfg, g, w)
            paid = {x["user_id"]: x for x in wins}
            for win in wins:
                pid = f"{w}:{g}:{win['place']}"
                try:
                    await db.mg_week_payouts.insert_one({"id": pid, "week": w, "game": g, "place": win["place"],
                                                         "user_id": win["user_id"], "username": win["username"],
                                                         "points": win["points"], "city": float(win["prize"].get("city") or 0),
                                                         "status": "paying", "created_at": _now_iso()})
                except DuplicateKeyError:
                    continue                                   # already paid (or being paid) by an earlier run
                try:
                    res = await mr.give_prize(db, win["user_id"], win["prize"], bid, win["place"])
                except Exception as e:                         # leave a trace for the admin; the prize is not retried
                    logger.error(f"week prize {pid}: {e}")
                    await db.mg_week_payouts.update_one({"id": pid}, {"$set": {"status": "failed", "error": str(e)[:300]}})
                    continue
                await db.mg_week_payouts.update_one({"id": pid}, {"$set": {"status": "paid", "paid_at": _now_iso()}})
                awarded += 1
                try:
                    from core.notify import notify_user
                    await notify_user(db, win["user_id"], "", "", type_key="minigame_prize", i18n_key="game_week_prize",
                                      i18n_vars={"place": win["place"], "game": GAME_NAMES_RU.get(g, g),
                                                 "city": int(res.get("city") or 0)},
                                      payload={"open_path": f"/games/{g}"})
                except Exception as e:
                    logger.debug(f"week prize notify: {e}")
            report[g] = {"players": players, "paid_places": mr.paid_places(players),
                         "leaders": [{"place": r["place"], "user_id": r["user_id"], "username": r["username"], "best": r["best"],
                                      "paid_place": (paid.get(r["user_id"]) or {}).get("place"),
                                      "city": float(((paid.get(r["user_id"]) or {}).get("prize") or {}).get("city") or 0)}
                                     for r in top]}
        given = await db.mg_week_payouts.find({"week": w}, {"_id": 0}).sort([("game", 1), ("place", 1)]).to_list(1000)
        await db.mg_campaigns.update_one({"id": f"week:{w}"}, {"$set": {
            "games": report, "prizes_given": given, "ends_at": week_ends_at_of(w),
            "total_city": round(sum(float(x.get("city") or 0) for x in given if x.get("status") == "paid"), 2),
            "finished_at": _now_iso()}})
    return {"awarded": awarded}


def week_ends_at_of(week: str) -> str:
    from datetime import datetime
    from core.timeutil import MSK
    monday = datetime.fromisoformat(week[1:]).replace(tzinfo=MSK)
    return (monday + timedelta(days=7)).isoformat()


async def week_report(db, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Every rating week for the admin report: finished weeks from their saved record, the current week live
    (who would get what if it ended now)."""
    out = []
    async for rec in db.mg_campaigns.find({"id": {"$regex": "^week:"}}, {"_id": 0}).sort("week", -1).limit(200):
        out.append({"week": rec.get("week"), "starts_at": rec["week"][1:],
                    "ends_at": rec.get("ends_at") or week_ends_at_of(rec["week"]), "finished_at": rec.get("finished_at"),
                    "total_city": rec.get("total_city") or round(sum(float(x.get("city") or 0) for x in rec.get("prizes_given") or []), 2),
                    "games": rec.get("games") or {}, "payouts": rec.get("prizes_given") or [], "live": False})
    cur = week_id()
    games: Dict[str, Any] = {}
    total = 0.0
    for g in all_games():
        bid = board_id(g, cur)
        players = await db.minigame_points.count_documents({"campaign_id": bid, "best": {"$gt": 0}})
        top = (await mr.leaderboard(db, bid, limit=10, prizes=[]))["rows"]
        wins = {x["user_id"]: x for x in await week_payouts(db, cfg, g, cur)}
        total += sum(float(x["prize"].get("city") or 0) for x in wins.values())
        games[g] = {"players": players, "paid_places": mr.paid_places(players),
                    "leaders": [{"place": r["place"], "user_id": r["user_id"], "username": r["username"], "best": r["best"],
                                 "paid_place": (wins.get(r["user_id"]) or {}).get("place"),
                                 "city": float(((wins.get(r["user_id"]) or {}).get("prize") or {}).get("city") or 0)} for r in top]}
    out.insert(0, {"week": cur, "starts_at": cur[1:], "ends_at": week_ends_at(), "finished_at": None, "total_city": round(total, 2),
                   "games": games, "payouts": [], "live": True})
    return {"weeks": out, "names": GAME_NAMES_RU, "generated_at": _now_iso()}


def _now_iso() -> str:
    return mr._iso()


GAME_NAMES_RU = {"sorter": "Сортировщик", "shooter": "Шутер", "racer": "Гонки", "basket": "Баскетбол", "snake": "Змейка",
                 "tower": "Башня", "g2048": "2048", "memory": "Память", "math": "Быстрый счёт", "tictac": "Крестики-нолики"}


async def week_payouts(db, cfg: Dict[str, Any], game: str, week: str) -> List[Dict[str, Any]]:
    """Who gets a prize of one game's week: by the record (ties — earlier), places 1–5, place N only with ≥ 2×N
    players; of accounts sharing a device only the highest is paid — the prize goes down the list."""
    prizes = prizes_for(cfg, game)
    bid = board_id(game, week)
    players = await db.minigame_points.count_documents({"campaign_id": bid, "best": {"$gt": 0}})
    last = min(mr.paid_places(players), max([int(p["to"]) for p in prizes] or [0]))
    if last <= 0:
        return []
    lb = await mr.leaderboard(db, bid, limit=last + 20, prizes=[])
    ids = [r["user_id"] for r in lb["rows"]]
    fps: Dict[str, set] = {}
    for f in await db.fingerprints.find({"user_id": {"$in": ids}, "visitor_id": {"$ne": None}},
                                        {"_id": 0, "user_id": 1, "visitor_id": 1}).to_list(5000):
        fps.setdefault(f["user_id"], set()).add(f["visitor_id"])
    seen: set = set()
    out: List[Dict[str, Any]] = []
    place = 0
    for row in lb["rows"]:
        mine = fps.get(row["user_id"], set())
        if mine & seen:                                   # a second account of a prize winner: skipped
            continue
        seen |= mine
        place += 1
        if place > last:
            break
        p = mr.prize_for(place, prizes)
        if p:
            out.append({"place": place, "user_id": row["user_id"], "username": row["username"], "points": row["points"], "prize": p})
    return out


async def week_winners(db, cfg: Dict[str, Any], week: Optional[str] = None) -> List[Dict[str, Any]]:
    """Who would get a prize if the week ended now (admin) — the same rules as the payout."""
    out = []
    for g in all_games():
        out += [{**w, "game": g} for w in await week_payouts(db, cfg, g, week or week_id())]
    return out


def _arcade_seed_names(game: str) -> Dict[str, str]:
    return mr._i18n("Game chest", "Игровой сундук", "Cofre de juego", "游戏宝箱", "Coffre de jeu", "Spieltruhe",
                    "ゲームの宝箱", "게임 상자", "Peti permainan")


async def seed_arcade_rewards(db) -> int:
    """Starting threshold rewards for every Arcade game (a chest for promotion points and one for the record) —
    only for a game that has no rewards yet, so admin edits are never overwritten."""
    import arcade
    acfg = await arcade.get_config(db)
    chest = "c_sorter" if await db.mg_containers.find_one({"id": "c_sorter"}) else None
    if not chest:
        return 0
    made = 0
    for g in arcade_games():
        if await db.mg_rewards.find_one({"game": g}):
            continue
        target = int(acfg["games"][g]["target_score"] or 1000)
        names = _arcade_seed_names(g)
        now = mr._iso()
        for code, cat, th in ((f"{g}_pts_chest", "points", target * 10), (f"{g}_best_chest", "best", target * 2)):
            await db.mg_rewards.insert_one({"id": f"r_{code}", "code": code, "game": g, "category": cat, "threshold": th,
                                            "type": "container", "container_id": chest, "name": names["ru"], "name_i18n": names,
                                            "description": "", "image_url": "", "is_active": True, "created_at": now,
                                            "booster_id": None, "frame_code": None, "nft_id": None})
            made += 1
    return made


WEEK_REPORT_HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Игры — отчёт по неделям</title>
<style>
:root{--bg:#07080c;--panel:#0f1118;--line:#232736;--text:#e9ecf5;--mute:#8b91a7;--gold:#ffd25e;--ok:#3ee08f;--warn:#ffb84d}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif}
header{padding:16px 20px;border-bottom:1px solid var(--line);display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
h1{font-size:20px;margin:0}header .m{color:var(--mute);font-size:12px}
.wrap{display:grid;grid-template-columns:300px 1fr;min-height:calc(100vh - 60px)}
@media(max-width:800px){.wrap{grid-template-columns:1fr}}
nav{border-right:1px solid var(--line);padding:10px;overflow:auto;max-height:calc(100vh - 60px)}
nav button{width:100%;text-align:left;background:var(--panel);border:1px solid var(--line);color:var(--text);border-radius:10px;padding:10px 12px;margin-bottom:8px;cursor:pointer}
nav button.on{border-color:var(--gold);box-shadow:0 0 0 1px var(--gold) inset}
nav .d{font-weight:700}nav .s{font-size:12px;color:var(--mute);display:flex;justify-content:space-between;margin-top:2px}
.live{color:var(--warn)}.done{color:var(--ok)}
main{padding:16px 20px}
.sum{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:14px}.sum div{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:10px 14px}
.sum b{display:block;font-size:20px;color:var(--gold)}.sum span{font-size:12px;color:var(--mute)}
.games{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px}
.card h3{margin:0 0 2px;font-size:15px}.card .n{font-size:12px;color:var(--mute);margin-bottom:8px}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:5px 6px;border-top:1px solid var(--line);font-size:13px}
th{color:var(--mute);font-weight:600}td.r,th.r{text-align:right}.paid{color:var(--gold);font-weight:700}.no{color:var(--mute)}
.empty{color:var(--mute);padding:8px 0}.tools{margin-left:auto}.tools button{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px;cursor:pointer}
</style></head><body>
<header><h1>🎮 Игры — отчёт по неделям</h1><span class="m" id="gen"></span><span class="tools"><button id="csv">Скачать CSV недели</button></span></header>
<div class="wrap"><nav id="weeks"></nav><main id="main"></main></div>
<script>
const DATA = /*DATA*/null;
const NAMES = DATA.names || {};
const fmt = (n) => Number(n || 0).toLocaleString('ru-RU', {maximumFractionDigits: 2});
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const MSK = {timeZone: 'Europe/Moscow'};
const range = (w) => { const s = new Date(w.starts_at + 'T00:00:00+03:00'); const e = new Date(s.getTime() + 6 * 864e5);
  return s.toLocaleDateString('ru-RU', {...MSK, day: 'numeric', month: 'short'}) + ' – ' + e.toLocaleDateString('ru-RU', {...MSK, day: 'numeric', month: 'short', year: 'numeric'}); };
let cur = 0;
document.getElementById('gen').textContent = 'Сформирован: ' + new Date(DATA.generated_at).toLocaleString('ru-RU', MSK) + ' МСК' + ' · неделя — пн 00:00 … вс 23:59 МСК, призы мест 1–5 — на бонусный баланс';
function nav() {
  const n = document.getElementById('weeks'); n.textContent = '';
  DATA.weeks.forEach((w, i) => {
    const b = el('button', i === cur ? 'on' : ''); b.onclick = () => { cur = i; nav(); show(); };
    b.appendChild(el('div', 'd', range(w)));
    const s = el('div', 's'); s.appendChild(el('span', w.live ? 'live' : 'done', w.live ? '● идёт сейчас' : '✓ завершена'));
    s.appendChild(el('span', '', (w.live ? 'будет начислено ' : 'начислено ') + fmt(w.total_city) + ' $CITY')); b.appendChild(s);
    n.appendChild(b);
  });
}
function show() {
  const w = DATA.weeks[cur]; const m = document.getElementById('main'); m.textContent = '';
  const sum = el('div', 'sum');
  const winners = Object.values(w.games || {}).reduce((a, g) => a + (g.leaders || []).filter((x) => x.city > 0).length, 0);
  const players = Object.values(w.games || {}).reduce((a, g) => a + (g.players || 0), 0);
  [[range(w), w.live ? 'неделя идёт — призы будут начислены в понедельник 00:00 МСК' : 'призы начислены ' + (w.finished_at ? new Date(w.finished_at).toLocaleString('ru-RU', MSK) + ' МСК' : '')],
   [fmt(w.total_city) + ' $CITY', w.live ? 'будет начислено, если неделя закончится сейчас' : 'начислено всего на бонусные балансы'],
   [String(winners), 'призёров'], [String(players), 'участий (игрок × игра)']].forEach(([a, b]) => { const d = el('div'); d.appendChild(el('b', '', a)); d.appendChild(el('span', '', b)); sum.appendChild(d); });
  m.appendChild(sum);
  const grid = el('div', 'games');
  Object.entries(w.games || {}).sort((a, b) => (b[1].players || 0) - (a[1].players || 0)).forEach(([g, x]) => {
    const c = el('div', 'card'); c.appendChild(el('h3', '', NAMES[g] || g));
    c.appendChild(el('div', 'n', 'Игроков: ' + (x.players || 0) + ' · оплачиваемых мест: ' + (x.paid_places || 0) + ' из 5'));
    if (!(x.leaders || []).length) { c.appendChild(el('div', 'empty', 'Никто не играл')); grid.appendChild(c); return; }
    const t = el('table'); const h = el('tr'); ['Место', 'Игрок', 'Рекорд', 'Начислено'].forEach((k, i) => h.appendChild(el('th', i > 1 ? 'r' : '', k))); t.appendChild(h);
    x.leaders.forEach((r) => { const tr = el('tr'); tr.appendChild(el('td', '', String(r.place))); tr.appendChild(el('td', '', '@' + r.username));
      tr.appendChild(el('td', 'r', fmt(r.best)));
      tr.appendChild(el('td', 'r ' + (r.city > 0 ? 'paid' : 'no'), r.city > 0 ? '+' + fmt(r.city) + ' $CITY' + (r.paid_place && r.paid_place !== r.place ? ' (приз ' + r.paid_place + ' места)' : '') : '—'));
      t.appendChild(tr); });
    c.appendChild(t); grid.appendChild(c);
  });
  m.appendChild(grid);
}
document.getElementById('csv').onclick = () => {
  const w = DATA.weeks[cur]; const rows = [['Неделя', 'Игра', 'Место', 'Игрок', 'Рекорд', 'Начислено $CITY']];
  Object.entries(w.games || {}).forEach(([g, x]) => (x.leaders || []).forEach((r) => rows.push([w.starts_at, NAMES[g] || g, r.place, r.username, r.best, r.city])));
  const csv = rows.map((r) => r.map((v) => '"' + String(v).replace(/"/g, '""') + '"').join(';')).join('\\n');
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\\ufeff' + csv], {type: 'text/csv'})); a.download = 'games-week-' + w.starts_at + '.csv'; a.click();
};
nav(); show();
</script></body></html>"""


def create_games_hub_router(db, get_current_user, get_current_admin=None) -> APIRouter:
    r = APIRouter()

    if get_current_admin is not None:
        @r.get("/api/admin/games/week-report")
        async def admin_week_report(_=Depends(get_current_admin)):
            import minigames as mg
            return await week_report(db, await mg.get_config(db))

        @r.get("/api/admin/games/week-report.html")
        async def admin_week_report_html(_=Depends(get_current_admin)):
            """The same report as a stand-alone page (the admin opens it in a new tab): weeks on the left, a click
            shows every game's leaders and what each of them got."""
            import json as _json
            from fastapi.responses import HTMLResponse
            import minigames as mg
            data = await week_report(db, await mg.get_config(db))
            blob = _json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
            return HTMLResponse(WEEK_REPORT_HTML.replace("/*DATA*/null", blob),
                                headers={"Cache-Control": "no-store", "Content-Disposition": 'inline; filename="games-weeks.html"'})

    @r.get("/api/games/config")
    async def public_config():
        """The side button «Игры» is shown only when the admin switched the games on («Аркада» → main switch)."""
        return {"button_enabled": await games_on(db)}

    @r.get("/api/games/hub")
    async def hub(current_user=Depends(get_current_user)):
        import arcade
        import minigames as mg
        uid = current_user.id
        is_admin = bool(getattr(current_user, "is_admin", False))
        cfg = await mg.get_config(db)
        acfg = await arcade.get_config(db)
        on = bool(acfg.get("enabled"))
        games: List[Dict[str, Any]] = []
        if on or is_admin:
            sorter_enabled = bool(cfg.get("sorter_enabled"))
            if sorter_enabled or is_admin:
                sb = await my_board(db, uid, board_id("sorter"))
                games.append({"id": "sorter", "kind": "sorter", "playable": sorter_enabled and on,
                              "enabled": sorter_enabled, "points": sb["points"], "place": sb["place"],
                              "best": await mr.game_best(db, uid, "sorter")})
            for g in arcade_games():
                gc = acfg["games"][g]
                if not gc["enabled"] and not is_admin:
                    continue
                b = await my_board(db, uid, board_id(g))
                games.append({"id": g, "kind": "arcade", "playable": True, "enabled": gc["enabled"],
                              "points": b["points"], "place": b["place"], "best": await mr.game_best(db, uid, g),
                              "chest_score": chest_score(cfg, acfg, g)})
        try:
            import game_nfts
            nft = await game_nfts.hub_summary(db, uid) if chests_on(cfg) else {}   # pieces come only in chests
            for g in games:
                if g["id"] in nft:
                    g["nft"] = nft[g["id"]]
        except Exception as e:
            logger.debug(f"hub nft: {e}")
        return {"enabled": on, "week": {"id": week_id(), "ends_at": week_ends_at()},
                "chests_enabled": chests_on(cfg),
                "chests_today": await mr.chests_today(db, uid), "chests_per_day": int(cfg.get("chests_per_day") or 0),
                "games": games, "user_id": uid}

    return r


async def clean_admin_patch(db, upd: Dict[str, Any], clean_prizes) -> None:
    """Validates the Arcade part of the games settings (in place). `clean_prizes(list) -> list` is minigames.py's prize check."""
    games = set(arcade_games())
    if "arcade_rewards_enabled" in upd:
        upd["arcade_rewards_enabled"] = bool(upd["arcade_rewards_enabled"])
    for k in ("sorter_enabled", "game_chests_enabled"):
        if k in upd:
            upd[k] = bool(upd[k])
    if "arcade_chest_score" in upd:
        upd["arcade_chest_score"] = {g: max(0, int(float(v or 0))) for g, v in dict(upd["arcade_chest_score"] or {}).items() if g in games}
    if "arcade_prizes" in upd:
        out = {}
        for g, prizes in dict(upd["arcade_prizes"] or {}).items():
            if g in games:
                out[g] = await clean_prizes(prizes or [])
        upd["arcade_prizes"] = out
