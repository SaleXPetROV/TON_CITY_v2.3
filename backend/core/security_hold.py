"""Security hold: no withdrawals for a while after a sensitive change of the account.

A new payout wallet or a new passkey (a withdrawal factor) starts a hold of HOLD_HOURS, and the owner is told
about it. If the change was not theirs, they have time to contact support before any money can leave.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

HOLD_HOURS = 24


def _parse(v: Any) -> Optional[datetime]:
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def active_hold(user_doc: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> Optional[datetime]:
    """The end of the hold if it is still running, else None."""
    until = _parse((user_doc or {}).get("security_hold_until"))
    now = now or datetime.now(timezone.utc)
    return until if until and until > now else None


async def start_hold(db, user_filter: Dict[str, Any], reason: str, hours: int = HOLD_HOURS) -> datetime:
    """Start (or extend — never shorten) the hold."""
    until = datetime.now(timezone.utc) + timedelta(hours=hours)
    u = await db.users.find_one(user_filter, {"_id": 0, "security_hold_until": 1}) or {}
    cur = _parse(u.get("security_hold_until"))
    if cur and cur > until:
        until = cur
    await db.users.update_one(user_filter, {"$set": {"security_hold_until": until.isoformat(),
                                                    "security_hold_reason": reason}})
    return until


async def notify_change(db, user_doc: Dict[str, Any], key: str, hours: int = HOLD_HOURS) -> None:
    """Tell the owner (in-app + Telegram, in their language). Never raises."""
    try:
        from core.notify import notify_user
        await notify_user(db, user_doc, "", "", type_key="security", priority="high",
                          i18n_key=key, i18n_vars={"hours": hours})
    except Exception as e:
        logger.warning(f"security notify ({key}) failed: {e}")
