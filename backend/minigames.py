"""Mini-game promotion «Сортировщик» (the first mini-game) — campaign, games, leaderboard, campaign end.

  GET  /api/minigames/event                 campaign info, my points / best / place / chests today (auth optional)
  GET  /api/minigames/leaderboard           places by campaign points + prizes of the places + `me` (always)
  POST /api/minigames/sorter/start          a new game: commit = sha256(session_id:seed), the first items, rules (synonym /api/game/start)
  POST /api/minigames/sorter/items          {session_id, from} -> the next items, never ahead of the fastest possible game (synonym /api/game/items)
  POST /api/minigames/sorter/finish         {session_id, actions:[{i,b,t}]} -> the SERVER replays the score and reveals the seed (synonym /api/game/finish)
Commit-reveal (ТЗ H5): the seed stays on the server until the game is finished, so a bot cannot compute the whole
game ahead with minigames_sorter.score. The app gets the items in portions: item i can be handed out only when
i ≤ (time since start) / (MIN_REACTION_MS + GAP_MS) + LEAD_ITEMS — the earliest moment a real game can reach it, plus a
lead for a smooth game. Taps on items never handed out are not counted. After the finish the seed is revealed and
anyone can check sha256(session_id:seed) == commit and replay the game.
  GET/PUT /api/admin/minigames/event        settings of the campaign; GET /api/admin/minigames/stats
  GET  /api/admin/minigames/campaign/preview   who gets which prize + linked accounts among the winners
  POST /api/admin/minigames/campaign/finish    give the prizes, close the campaign (synonym /api/admin/campaign/end)
Rewards (thresholds, chests, puzzles, boosters, NFT): minigame_rewards.py / minigame_rewards_routes.py.
"""
import hashlib
import logging
import random
import statistics
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

import minigame_rewards as mr
import minigames_sorter as ms

logger_mg = logging.getLogger(__name__)
EVENT_ID = "sorter_week_1"
DEFAULTS = {
    "enabled": False, "event_id": EVENT_ID, "game": "sorter", "title": "Сортировщик",
    # The player's guide (documentation/rewards/games.md) describes 9 games WITHOUT the Sorter and WITHOUT chests:
    # both are off by default; the admin may switch them on again («Аркада» tab), knowing the guide says otherwise.
    "sorter_enabled": False,               # the Sorter among the «Игры» (the main switch is «Аркада» → enabled)
    "game_chests_enabled": False,          # a chest for a good Arcade game (and the NFT piece inside it)
    "starts_at": "", "ends_at": "",
    "attempts_per_day": 0,                 # 0 = unlimited games (the spec); chests are limited instead
    "daily_cap": 100,                      # anti-cheat ceiling of games per MSK day
    "xp_by_stars": {"1": 10, "2": 20, "3": 35},
    "star_points": [300, 1000, 2000],      # points for ★ / ★★ / ★★★ (endless game: no maximum)
    # a chest for a game: the admin's container, only from chest_min_stars, not more than chests_per_day a day
    "chest_container_id": "c_sorter", "chest_min_stars": 2, "chests_per_day": 4,
    # prizes of the week's list of leaders (by the best game): places 1–5, $CITY on the bonus balance only
    "leaderboard_prizes": [{"from": 1, "to": 1, "kind": "city", "city": 1000}, {"from": 2, "to": 2, "kind": "city", "city": 600},
                           {"from": 3, "to": 3, "kind": "city", "city": 400}, {"from": 4, "to": 4, "kind": "city", "city": 250},
                           {"from": 5, "to": 5, "kind": "city", "city": 150}],
    "prizes": [],                          # legacy (city only) — converted to leaderboard_prizes
    # the Arcade games play into the same promotion (games_hub.py): each has its own list of leaders and prizes
    "arcade_rewards_enabled": True, "arcade_prizes": {}, "arcade_chest_score": {},
}
SESSION_TTL_MIN = 10
CHUNK_ITEMS = 20                      # items in one portion (/items)
LEAD_ITEMS = 30                       # how far beyond the fastest possible game the items may be handed out
STEP_MS = ms.MIN_REACTION_MS + ms.GAP_MS   # the fastest possible time between two items


def seed_commit(session_id: str, seed: int) -> str:
    """The commitment published at the start: sha256("<session_id>:<seed>") (hex)."""
    return hashlib.sha256(f"{session_id}:{int(seed)}".encode()).hexdigest()


def items_allowed(elapsed_ms: float) -> int:
    """How many items (from item 0) may be known to the app `elapsed_ms` after the start."""
    return max(0, min(ms.MAX_ITEMS, int(max(0.0, elapsed_ms) // STEP_MS) + LEAD_ITEMS))


def public_items(seed: int, start: int, end: int) -> list:
    return [{"i": it["i"], "type": it["type"], "hazard": it["hazard"], "window": it["window"]}
            for it in ms.make_items(int(seed), end)[start:end]]
FLAT_MIN_ITEMS, FLAT_MAX_SPREAD_MS = 50, 20


def _now():
    return datetime.now(timezone.utc)


def _parse(s) -> Optional[datetime]:
    if not s:
        return None
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _msk_day() -> str:
    from core.timeutil import msk_today_str
    return msk_today_str()


async def get_config(db) -> Dict[str, Any]:
    doc = await db.admin_settings.find_one({"type": "minigame_event"}, {"_id": 0}) or {}
    cfg = {**DEFAULTS, **{k: v for k, v in doc.items() if k in DEFAULTS}}
    if not doc.get("leaderboard_prizes") and doc.get("prizes"):        # old settings: city prizes
        cfg["leaderboard_prizes"] = [{"from": p["from"], "to": p["to"], "kind": "city", "city": p.get("city", 0)} for p in doc["prizes"]]
    cfg["finalized"] = doc.get("finalized")
    return cfg


DOCS_GAMES_MARK = "docs_games_v1"


async def apply_docs_games_once(db) -> bool:
    """Once per database: the settings saved before the guide changed (10 games, chests) are brought to it —
    the Sorter and the chest of a good game are switched off. Later admin choices are kept (it runs once).
    A database without these settings yet is created already marked: its defaults are the guide's."""
    await db.admin_settings.update_one({"type": "minigame_event"},
                                       {"$setOnInsert": {"type": "minigame_event", "migrations": [DOCS_GAMES_MARK]}},
                                       upsert=True)
    res = await db.admin_settings.update_one({"type": "minigame_event", "migrations": {"$ne": DOCS_GAMES_MARK}},
                                             {"$set": {"sorter_enabled": False, "game_chests_enabled": False},
                                              "$addToSet": {"migrations": DOCS_GAMES_MARK}})
    return bool(res.modified_count)


def is_active(cfg, now=None) -> bool:
    now = now or _now()
    s, e = _parse(cfg.get("starts_at")), _parse(cfg.get("ends_at"))
    return bool(cfg.get("enabled")) and cfg.get("finalized") != cfg.get("event_id") and \
        (s is None or s <= now) and (e is None or now < e)


async def _games_today(db, uid, cfg) -> int:
    return await db.minigame_sessions.count_documents({"user_id": uid, "game": "sorter", "day": _msk_day()})


def _attempts_left(cfg, used: int) -> Optional[int]:
    lim = int(cfg.get("attempts_per_day") or 0)
    return None if lim <= 0 else max(0, lim - used)


def _item_no(a) -> Optional[int]:
    try:
        return int(a.get("i"))
    except (TypeError, ValueError, AttributeError):
        return None


def reaction_times(seed: int, actions) -> list:
    """Reaction time of every counted tap (same timeline as minigames_sorter.score)."""
    items = ms.make_items(seed)
    by = {}
    for a in actions or []:
        try:
            by.setdefault(int(a.get("i")), (int(a.get("b")), float(a.get("t"))))
        except (TypeError, ValueError, AttributeError):
            continue
    at, lives, out = 0.0, ms.LIVES, []
    for it in items:
        if lives <= 0:
            break
        a = by.get(it["i"])
        end = at + it["window"]
        resolved = end
        if a and at + ms.MIN_REACTION_MS <= a[1] <= end:
            resolved = a[1]
            out.append(a[1] - at)
            ok = (a[0] == -1) if it["hazard"] else (a[0] == it["type"])
        else:
            ok = it["hazard"]
        if not ok:
            lives -= 1
        at = resolved + ms.GAP_MS
    return out


async def finish_campaign(db, now=None, force: bool = False) -> Dict[str, Any]:
    """Give the prizes of the list of leaders ONCE, then close the campaign (its points stop counting).
    The best score (all time) is never reset. Called by the admin button or by the end date."""
    cfg = await get_config(db)
    e = _parse(cfg.get("ends_at"))
    if not force and (not e or (now or _now()) < e):
        return {"awarded": 0, "finished": False}
    cid = cfg["event_id"]
    claimed = await db.admin_settings.update_one({"type": "minigame_event", "finalized": {"$ne": cid}},
                                                 {"$set": {"finalized": cid, "enabled": False}})
    if not claimed.modified_count:
        return {"awarded": 0, "finished": False, "reason": "already_finished"}
    prizes = cfg.get("leaderboard_prizes") or []
    last = max([int(p.get("to", 0)) for p in prizes] or [0])
    lb = await mr.leaderboard(db, cid, limit=max(1, last), prizes=prizes)
    given = []
    for row in lb["rows"]:
        p = mr.prize_for(row["place"], prizes)
        if not p:
            continue
        res = await mr.give_prize(db, row["user_id"], p, cid, row["place"])
        given.append({"place": row["place"], "user_id": row["user_id"], "username": row["username"], "points": row["points"], **res})
        try:
            from core.notify import notify_user
            await notify_user(db, row["user_id"], f"🏆 {cfg['title']}: {row['place']} место!",
                              "Приз зачислен — откройте «Награды».", type_key="minigame_prize")
        except Exception:
            pass
    players = await db.minigame_points.count_documents({"campaign_id": cid})
    arcade_given = []                                     # (legacy promotion end; weekly ratings: games_hub.finalize_weeks)
    report = {"campaign_id": cid, "title": cfg["title"], "starts_at": cfg.get("starts_at"), "ends_at": cfg.get("ends_at"),
              "finished_at": _now().isoformat(), "prizes_given": given, "arcade_prizes_given": arcade_given,
              "players_with_points": players}
    await db.mg_campaigns.update_one({"id": cid}, {"$set": {"id": cid, **report}}, upsert=True)
    return {"awarded": len(given) + len(arcade_given), "finished": True, "report": report}


async def finalize(db, now=None) -> Dict[str, int]:
    """Scheduled every 10 min: when a rating week is over, its prizes are given once (games_hub.finalize_weeks).
    There is no promotion any more — the games work whenever the admin switched them on."""
    import games_hub
    return await games_hub.finalize_weeks(db, now)


def create_minigames_router(db, get_current_user, get_current_admin, get_optional_user=None) -> APIRouter:
    r = APIRouter()

    async def _me(request: Request):
        if not get_optional_user:
            return None
        try:
            me = await get_optional_user(request)
        except Exception:
            return None
        return (me.id if hasattr(me, "id") else (me or {}).get("id")) if me else None

    @r.get("/api/minigames/event")
    async def event(request: Request):
        """The Sorter: rules, chest conditions, this week's rating (no promotion: playable while the games are on)."""
        import games_hub
        cfg = await get_config(db)
        prizes = await mr.describe_prizes(db, games_hub.prizes_for(cfg, "sorter"))
        bid = games_hub.board_id("sorter")
        out = {"enabled": cfg["enabled"], "active": await games_hub.sorter_on(db, cfg), "event_id": bid, "game": cfg["game"],
               "title": cfg["title"], "starts_at": "", "ends_at": games_hub.week_ends_at(),
               "attempts_per_day": cfg["attempts_per_day"], "xp_by_stars": cfg["xp_by_stars"], "prizes": prizes,
               "star_points": cfg["star_points"], "lives": ms.LIVES,
               "chest_min_stars": cfg["chest_min_stars"], "chests_per_day": cfg["chests_per_day"],
               "chest_min_points": int(cfg["star_points"][max(0, int(cfg["chest_min_stars"]) - 1)]),
               "top": (await mr.leaderboard(db, bid, limit=20, prizes=games_hub.prizes_for(cfg, "sorter")))["rows"]}
        uid = await _me(request)
        if uid:
            lb = await mr.leaderboard(db, bid, uid=uid, limit=1, prizes=games_hub.prizes_for(cfg, "sorter"))
            u = await db.users.find_one({"id": uid}, {"_id": 0, "mg_best_score": 1}) or {}
            unopened = await db.mg_user_containers.count_documents({"user_id": uid, "status": "unopened"})
            boosters = await db.mg_user_boosters.count_documents({"user_id": uid, "status": "available"})
            out["me"] = {"attempts_left": _attempts_left(cfg, await _games_today(db, uid, cfg)),
                         "points": lb["me"]["points"], "place": lb["me"]["place"], "best": int(u.get("mg_best_score") or 0),
                         "chests_today": await mr.chests_today(db, uid), "unopened": unopened, "boosters_available": boosters}
        return out

    @r.get("/api/minigames/leaderboard")
    async def leaders(request: Request, limit: int = 100, game: str = "sorter"):
        """This week's list of leaders of ONE game (each game has its own, games_hub.py)."""
        import games_hub
        cfg = await get_config(db)
        game = game if game in games_hub.all_games() else "sorter"
        out = await mr.leaderboard(db, games_hub.board_id(game), uid=await _me(request),
                                   limit=max(1, min(500, limit)), prizes=games_hub.prizes_for(cfg, game))
        out["game"] = game
        out["ends_at"] = games_hub.week_ends_at()
        return out

    async def _start(current_user):
        import games_hub
        cfg = await get_config(db)
        if not await games_hub.sorter_on(db, cfg):
            raise HTTPException(status_code=403, detail="event_not_active")
        uid = current_user.id
        used = await _games_today(db, uid, cfg)
        if used >= int(cfg.get("daily_cap") or 100):
            await mr.log_anomaly(db, uid, "daily_cap", details={"games_today": used})
            raise HTTPException(status_code=429, detail="daily_cap")
        left = _attempts_left(cfg, used)
        if left is not None and left <= 0:
            raise HTTPException(status_code=429, detail="no_attempts_left")
        seed = random.SystemRandom().randrange(1, 2 ** 32 - 1)
        sid = str(uuid.uuid4())
        first = items_allowed(0)
        commit = seed_commit(sid, seed)
        await db.minigame_sessions.insert_one({"id": sid, "user_id": uid, "event_id": games_hub.week_id(), "game": "sorter",
                                               "seed": seed, "commit": commit, "revealed": first, "day": _msk_day(),
                                               "status": "active", "started_at": _now().isoformat()})
        # commit-reveal: only the commitment and the first items — the seed is revealed by the finish
        return {"session_id": sid, "commit": commit, "commit_alg": "sha256(session_id:seed)",
                "items": public_items(seed, 0, first), "total_items": ms.MAX_ITEMS,
                "rules": {"lives": ms.LIVES, "gap_ms": ms.GAP_MS, "min_reaction_ms": ms.MIN_REACTION_MS,
                          "chunk": CHUNK_ITEMS}}

    @r.post("/api/minigames/sorter/start")
    async def start(current_user=Depends(get_current_user)):
        return await _start(current_user)

    async def _items(body: Dict[str, Any], current_user):
        """The next portion of items of an active game — never further than the fastest real game could be."""
        s = await db.minigame_sessions.find_one({"id": body.get("session_id"), "user_id": current_user.id},
                                                {"_id": 0, "id": 1, "seed": 1, "status": 1, "started_at": 1, "revealed": 1})
        if not s:
            raise HTTPException(status_code=404, detail="session_not_found")
        if s.get("status") != "active":
            raise HTTPException(status_code=409, detail="session_already_finished")
        try:
            start_i = max(0, int(body.get("from") or 0))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="bad_from")
        elapsed_ms = (_now() - _parse(s["started_at"])).total_seconds() * 1000
        allowed = items_allowed(elapsed_ms)
        end = min(start_i + CHUNK_ITEMS, allowed)
        if end > int(s.get("revealed") or 0):
            await db.minigame_sessions.update_one({"id": s["id"]}, {"$max": {"revealed": end}})
        out = {"items": public_items(s["seed"], start_i, end) if end > start_i else [], "total_items": ms.MAX_ITEMS}
        if end < min(start_i + CHUNK_ITEMS, ms.MAX_ITEMS):         # asked too early: when the next item is due
            out["retry_ms"] = int(STEP_MS - (elapsed_ms % STEP_MS)) + 1
        return out

    @r.post("/api/minigames/sorter/items")
    async def items(body: Dict[str, Any], current_user=Depends(get_current_user)):
        return await _items(body, current_user)

    @r.post("/api/game/items")
    async def items_alias(body: Dict[str, Any], current_user=Depends(get_current_user)):
        return await _items(body, current_user)

    @r.post("/api/game/start")
    async def start_alias(current_user=Depends(get_current_user)):
        return await _start(current_user)

    async def _finish(body: Dict[str, Any], current_user):
        uid = current_user.id
        s = await db.minigame_sessions.find_one({"id": body.get("session_id"), "user_id": uid}, {"_id": 0})
        if not s:
            raise HTTPException(status_code=404, detail="session_not_found")
        # one result per session (atomic), and only within its time limit
        claimed = await db.minigame_sessions.update_one({"id": s["id"], "status": "active"}, {"$set": {"status": "finishing"}})
        if not claimed.modified_count:
            raise HTTPException(status_code=409, detail="session_already_finished")
        started = _parse(s["started_at"])
        actions = body.get("actions") if isinstance(body.get("actions"), list) else []
        actions = actions[: ms.MAX_ITEMS * 2]
        if "revealed" in s:                    # a tap on an item the app never got cannot be a real tap
            seen = int(s.get("revealed") or 0)
            actions = [a for a in actions if isinstance(a, dict) and _item_no(a) is not None and _item_no(a) < seen]
        res = ms.score(int(s["seed"]), actions)
        elapsed_ms = (_now() - started).total_seconds() * 1000
        items_played = res["last_item"] + 1
        reason = None
        if elapsed_ms > SESSION_TTL_MIN * 60 * 1000:
            reason = "too_late"                                   # the session lives 10 minutes
        elif res["duration_ms"] > elapsed_ms + 2000 and len(actions) > 0:
            reason = "impossible"                                 # longer than the real time since start (+2 s network)
        elif len(actions) > 0 and elapsed_ms + 2000 < items_played * (ms.MIN_REACTION_MS + ms.GAP_MS):
            reason = "too_fast"                                   # shorter than the pauses between its items
        cfg = await get_config(db)
        points = 0 if reason else res["points"]
        if reason:
            await mr.log_anomaly(db, uid, reason, s["id"], {"replay_ms": res["duration_ms"], "elapsed_ms": round(elapsed_ms),
                                                            "claimed_points": res["points"]})
        rts = reaction_times(int(s["seed"]), actions) if not reason else []
        if len(rts) >= FLAT_MIN_ITEMS and statistics.pstdev(rts) < FLAT_MAX_SPREAD_MS:
            await mr.log_anomaly(db, uid, "flat_reaction", s["id"], {"stdev_ms": round(statistics.pstdev(rts), 1), "taps": len(rts)})
        st = ms.stars(points, tuple(cfg.get("star_points") or (300, 1000, 2000)))
        xp = int((cfg.get("xp_by_stars") or {}).get(str(st), 0)) if st else 0
        if xp:
            try:
                import city_pass
                xp = await city_pass.add_xp(db, uid, "quest", xp)        # ×2 XP booster is applied inside
            except Exception:
                xp = 0
        await db.minigame_sessions.update_one({"id": s["id"]}, {"$set": {
            "status": "done", "points": points, "stars": st, "xp": xp, "cleared": res["cleared"], "best_combo": res["best_combo"],
            "rejected": bool(reason), "reject_reason": reason, "finished_at": _now().isoformat(),
            "actions": actions, "replay_ms": res["duration_ms"], "elapsed_ms": round(elapsed_ms)}})   # kept for audits / disputes
        # best of THIS campaign (legacy board) + all-time best + campaign points
        prev = await db.minigame_scores.find_one({"event_id": s["event_id"], "user_id": uid}, {"_id": 0, "best": 1})
        if points > int((prev or {}).get("best", 0)):
            await db.minigame_scores.update_one({"event_id": s["event_id"], "user_id": uid},
                                                {"$set": {"event_id": s["event_id"], "user_id": uid, "best": points, "stars": st,
                                                          "best_at": _now().isoformat()}}, upsert=True)
        best, new_best = await mr.update_best(db, uid, points)
        import games_hub
        active = await games_hub.sorter_on(db, cfg)
        bid = games_hub.board_id("sorter")
        cpoints = await mr.add_points(db, uid, bid, points if active else 0)
        if active and not reason:
            await mr.set_best(db, uid, bid, points)          # the week's record → the list of leaders
        # the player left in the middle of the game (the app sent the finish while closing): what was won is
        # opened anyway and they get a notification in Telegram too; otherwise the app shows the opening itself
        notify = "full" if body.get("background") else "app"
        new = await mr.check_thresholds(db, uid, bid if active else "", cpoints, best, notify=notify)
        chests = games_hub.chests_on(cfg)                     # the chest of a good game: the switch of all games
        chest = await mr.game_chest(db, uid, s["id"], st, cfg, notify=notify) if (active and not reason and chests) else \
            {"given": False, "reason": "rejected" if reason else ("inactive" if not active else "chests_off"),
             "chests_today": await mr.chests_today(db, uid), "chests_per_day": int(cfg.get("chests_per_day") or 0)}
        nft = {}
        if active and not reason:                     # the Sorter's NFT: total points + a piece in its chest (100 %)
            try:
                import game_nfts
                nft = await game_nfts.after_game(db, uid, "sorter", int(points))
                await game_nfts.chest_piece(db, uid, "sorter", chest)
            except Exception as e:
                logger_mg.warning(f"sorter nft after game: {e}")
        return {"points": points, "stars": st, "xp": xp, "cleared": res["cleared"], "best_combo": res["best_combo"],
                # reveal: the seed of the finished game — sha256(session_id:seed) must equal the commit of the start
                "seed": int(s["seed"]), "commit": s.get("commit") or seed_commit(s["id"], s["seed"]),
                "new_best": new_best, "best_score": best, "campaign_points": cpoints,
                "rejected": bool(reason), "reject_reason": reason, "chest": chest,
                "chests_today": chest.get("chests_today"), "chests_per_day": chest.get("chests_per_day"),
                "new_rewards": [{"id": n["reward"]["id"], "type": n["reward"]["type"], "name": n["reward"]["name"],
                                 "name_i18n": n["reward"].get("name_i18n")} for n in new],
                "new_containers": [n["user_container_id"] for n in new if n.get("user_container_id")],
                # chests already opened (the game chest + chests of reward thresholds): the app plays the opening
                "opened_chests": ([chest["chest"]] if chest.get("chest") else []) + [n["chest"] for n in new if n.get("chest")],
                "new_boosters": [n["user_booster_id"] for n in new if n.get("user_booster_id")],
                "total_points": nft.get("total_points"), "nft_enabled": bool(nft.get("enabled")) and chests,
                "nft_piece": chest.get("nft_piece"),
                "attempts_left": _attempts_left(cfg, await _games_today(db, uid, cfg))}

    @r.post("/api/minigames/sorter/finish")
    async def finish(body: Dict[str, Any], current_user=Depends(get_current_user)):
        return await _finish(body, current_user)

    @r.post("/api/game/finish")
    async def finish_alias(body: Dict[str, Any], current_user=Depends(get_current_user)):
        return await _finish(body, current_user)

    # ───────────── admin ─────────────
    @r.get("/api/admin/minigames/event")
    async def a_get(_=Depends(get_current_admin)):
        return await get_config(db)

    async def _clean_prizes(items) -> list:
        pr = []
        for p in items or []:
            a, b = int(p.get("from", 0)), int(p.get("to", 0))
            kind = p.get("kind") or "city"
            if not (1 <= a <= b <= mr.WEEKLY_PLACES) or kind != "city":
                raise HTTPException(status_code=400, detail=f"Призы недели — только места 1–{mr.WEEKLY_PLACES} и только $CITY "
                                                            f"на бонусный баланс (сейчас: {a}–{b}, {kind})")
            item = {"from": a, "to": b, "kind": kind}
            if kind == "city":
                item["city"] = max(0.0, float(p.get("city") or 0))
            else:
                coll = {"reward": "mg_rewards", "container": "mg_containers", "booster": "mg_boosters", "nft": "mg_nfts"}[kind]
                if not await db[coll].find_one({"id": p.get("ref_id")}):
                    raise HTTPException(status_code=400, detail=f"Призы {a}–{b}: не выбран объект")
                item["ref_id"] = p["ref_id"]
            pr.append(item)
        pr.sort(key=lambda x: x["from"])
        for x, y in zip(pr, pr[1:]):
            if y["from"] <= x["to"]:
                raise HTTPException(status_code=400, detail=f"Призы: места {x['from']}–{x['to']} и {y['from']}–{y['to']} пересекаются")
        return pr

    @r.put("/api/admin/minigames/event")
    async def a_put(body: Dict[str, Any], _=Depends(get_current_admin)):
        upd = {k: v for k, v in body.items() if k in DEFAULTS}
        if "star_points" in upd:
            sp = sorted(max(0, int(float(x))) for x in list(upd["star_points"])[:3])
            if len(sp) != 3:
                raise HTTPException(status_code=400, detail="star_points: три числа")
            upd["star_points"] = sp
        if "attempts_per_day" in upd:
            upd["attempts_per_day"] = max(0, min(50, int(upd["attempts_per_day"] or 0)))
        if "daily_cap" in upd:
            upd["daily_cap"] = max(1, min(1000, int(upd["daily_cap"] or 100)))
        if "chest_min_stars" in upd:
            upd["chest_min_stars"] = max(1, min(3, int(upd["chest_min_stars"] or 2)))
        if "chests_per_day" in upd:
            upd["chests_per_day"] = max(0, min(50, int(upd["chests_per_day"] or 0)))
        if "chest_container_id" in upd and upd["chest_container_id"]:
            if not await db.mg_containers.find_one({"id": upd["chest_container_id"]}):
                raise HTTPException(status_code=400, detail="Такого сундука нет")
        if "xp_by_stars" in upd:
            upd["xp_by_stars"] = {str(k): max(0, int(v)) for k, v in dict(upd["xp_by_stars"]).items() if str(k) in ("1", "2", "3")}
        if "leaderboard_prizes" in upd:
            pr = await _clean_prizes(upd["leaderboard_prizes"] or [])
            upd["leaderboard_prizes"] = pr
            upd["prizes"] = []
        import games_hub
        await games_hub.clean_admin_patch(db, upd, _clean_prizes)
        for k in ("starts_at", "ends_at"):
            if k in upd and upd[k]:
                try:
                    upd[k] = _parse(upd[k]).isoformat()
                except Exception:
                    raise HTTPException(status_code=400, detail=f"{k}: неверная дата")
        if "event_id" in upd and upd["event_id"] != (await get_config(db))["event_id"]:
            upd["finalized"] = None                       # a NEW campaign: points from zero, prizes can be given again
        await db.admin_settings.update_one({"type": "minigame_event"}, {"$set": {"type": "minigame_event", **upd}}, upsert=True)
        return await get_config(db)

    @r.get("/api/admin/minigames/campaign/preview")
    async def a_preview(_=Depends(get_current_admin)):
        """Who gets a prize if this week ended now (every game). The prizes are given automatically on Monday 00:00 MSK."""
        import games_hub
        cfg = await get_config(db)
        winners = await games_hub.week_winners(db, cfg)
        return {"week": games_hub.week_id(), "ends_at": games_hub.week_ends_at(), "winners": winners,
                "linked": await mr.linked_winners(db, list({w["user_id"] for w in winners}))}

    async def _a_finish():
        raise HTTPException(status_code=410, detail="Акций больше нет: призы рейтинга недели выдаются автоматически в понедельник 00:00 МСК")

    @r.post("/api/admin/minigames/campaign/finish")
    async def a_finish(_=Depends(get_current_admin)):
        return await _a_finish()

    @r.post("/api/admin/campaign/end")
    async def a_finish_alias(_=Depends(get_current_admin)):
        return await _a_finish()

    @r.get("/api/admin/minigames/stats")
    async def a_stats(_=Depends(get_current_admin)):
        import games_hub
        cfg = await get_config(db)
        q = {"event_id": games_hub.week_id(), "status": "done"}
        plays = await db.minigame_sessions.count_documents(q)
        players = len(await db.minigame_sessions.distinct("user_id", q))
        rejected = await db.minigame_sessions.count_documents({**q, "rejected": True})
        st = {str(k): await db.minigame_sessions.count_documents({**q, "stars": k}) for k in (0, 1, 2, 3)}
        best_game = await db.minigame_sessions.find({"status": "done", "rejected": {"$ne": True}}, {"_id": 0, "user_id": 1, "points": 1, "finished_at": 1}) \
            .sort("points", -1).limit(1).to_list(1)
        if best_game:
            u = await db.users.find_one({"id": best_game[0]["user_id"]}, {"_id": 0, "username": 1}) or {}
            best_game[0]["username"] = u.get("username")
        top_best = await db.users.find({"mg_best_score": {"$gt": 0}}, {"_id": 0, "id": 1, "username": 1, "mg_best_score": 1}) \
            .sort("mg_best_score", -1).limit(10).to_list(10)
        lb = await mr.leaderboard(db, games_hub.board_id("sorter"), limit=50, prizes=games_hub.prizes_for(cfg, "sorter"))
        return {"plays": plays, "players": players, "rejected": rejected, "stars": st,
                "best_game": best_game[0] if best_game else None, "top_best": top_best, "top": lb["rows"]}

    return r
