"""Per-account limit of wrong answers (2FA codes, re-authentication).

The counter lives on the user document (`<field>: {count, since}`), so it holds across workers and restarts and
cannot be dodged by changing IP. MAX_FAILS wrong answers inside WINDOW_MIN minutes lock the check until the
window ends; a right answer clears the counter.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import HTTPException

MAX_FAILS = 5
WINDOW_MIN = 15


def _state(user_doc: Dict[str, Any], field: str):
    fails = user_doc.get(field) or {}
    try:
        since = datetime.fromisoformat(str(fails.get("since")))
    except Exception:
        since = None
    in_window = bool(since) and datetime.now(timezone.utc) - since < timedelta(minutes=WINDOW_MIN)
    return in_window, int(fails.get("count") or 0) if in_window else 0


def ensure_not_locked(user_doc: Dict[str, Any], field: str, detail: str = "too_many_attempts") -> None:
    _, count = _state(user_doc, field)
    if count >= MAX_FAILS:
        raise HTTPException(status_code=429, detail=detail)


async def record_fail(db, user_doc: Dict[str, Any], field: str) -> None:
    in_window, _ = _state(user_doc, field)
    flt = {"id": user_doc["id"]}
    if in_window:
        await db.users.update_one(flt, {"$inc": {f"{field}.count": 1}})
    else:
        await db.users.update_one(flt, {"$set": {field: {"count": 1, "since": datetime.now(timezone.utc).isoformat()}}})


async def clear(db, user_doc: Dict[str, Any], field: str) -> None:
    if user_doc.get(field):
        await db.users.update_one({"id": user_doc["id"]}, {"$unset": {field: ""}})
