"""The account of the player whose request is being answered: read once, used by everybody in this request.

The guard of sessions, «who is this?» and the handler itself each read the same record within a few milliseconds.

  * the token check leaves what it read for `find_user_by_sub` (any request, once);
  * while a page is only being SHOWN (GET), the handler may take the record too: `take` gives it once — whoever reads
    the player again after that gets him from the database; `look` is for what does not change under a request
    (identifiers, language).

A request that changes something always reads the player itself: money and stock never come from here.
"""
import time
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

KEEP_S = 2.0                     # a background task started by the request must not find an old record here
_request: ContextVar[Optional[dict]] = ContextVar("signed_in", default=None)


def begin(method: str) -> None:
    _request.set({"show": method == "GET"})


def found(db, sub: str, docs: List[Dict[str, Any]]) -> None:
    """The token check has just read every account this subject may name."""
    r = _request.get()
    if r is not None:
        r["sub"] = (db, sub, docs, time.monotonic())


def by_sub(db, sub: str) -> Optional[List[Dict[str, Any]]]:
    r = _request.get()
    hit = r and r.pop("sub", None)
    return hit[2] if hit and hit[0] is db and hit[1] == sub and time.monotonic() - hit[3] < KEEP_S else None


def is_player(db, doc: Dict[str, Any]) -> None:
    """This is the player (the whole record, before anybody changes it)."""
    r = _request.get()
    if r and r["show"] and "me" not in r and doc.get("id"):
        r["me"] = (db, dict(doc), time.monotonic())


def changed() -> None:
    """The record was changed while the request was being let in."""
    r = _request.get()
    if r:
        r.pop("me", None)


def look(db, user_id: Any) -> Optional[Dict[str, Any]]:
    """Read only, please: this is not a copy."""
    r = _request.get()
    me = r and r.get("me")
    return me[1] if me and me[0] is db and me[1]["id"] == user_id and time.monotonic() - me[2] < KEEP_S else None


def take(db, user_id: Any) -> Optional[Dict[str, Any]]:
    me = look(db, user_id)
    if me is None or _request.get().get("taken"):
        return None
    _request.get()["taken"] = True
    return dict(me)
