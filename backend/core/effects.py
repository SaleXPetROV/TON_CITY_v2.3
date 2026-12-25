"""ONE rule for boosters: not more than MAX_ACTIVE effects at the same time.

Counted effects: «Автозапуск смен» (users.auto_shift_until), «Защита склада» (decay_protected_until),
«×2 XP» (xp_x2_until) and every active tier-3 resource buff (users.active_resource_buffs).
Extending an effect that is already running does not add a new one, so it is always allowed.
«Ремонт всех бизнесов» is instant and not counted.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

MAX_ACTIVE = 2
TIMED = {"auto_shift": "auto_shift_until", "warehouse_guard": "decay_protected_until", "xp_x2": "xp_x2_until"}


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def active_effects(user: Dict[str, Any], now: Optional[datetime] = None) -> List[str]:
    """Keys of the effects running now: 'auto_shift', 'warehouse_guard', 'xp_x2', 't3:<resource>'."""
    now = now or datetime.now(timezone.utc)
    out = [k for k, f in TIMED.items() if (_parse((user or {}).get(f)) or now) > now]
    for b in (user or {}).get("active_resource_buffs") or []:
        t = _parse(b.get("expires_at"))
        if t and t > now:
            out.append(f"t3:{b.get('resource_id')}")
    return out


def can_activate(user: Dict[str, Any], key: str, now: Optional[datetime] = None) -> bool:
    """key: 'auto_shift' | 'warehouse_guard' | 'xp_x2' | 't3:<resource>'."""
    act = active_effects(user, now)
    return key in act or len(act) < MAX_ACTIVE


def leave_penalty(user: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The running penalty for leaving an alliance (alliances.leave, users.alliance_leave_penalty): {pct, until,
    blocked}, None when there is none or its time is over. It lowers the output of EVERY business of the player;
    blocked — the maximum was reached: no alliance until the end."""
    p = (user or {}).get("alliance_leave_penalty")
    if not isinstance(p, dict):
        return None
    until = _parse(p.get("until"))
    try:
        pct = float(p.get("pct") or 0)
    except (TypeError, ValueError):
        return None
    if not until or until <= (now or datetime.now(timezone.utc)) or not 0 < pct <= 100:
        return None
    return {"pct": pct, "until": until.isoformat(), "blocked": bool(p.get("blocked"))}


def leave_penalty_mult(user: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> float:
    """×0.95 … ×0.80 — applied AFTER the output cap, so a player with many buffs loses the same share."""
    p = leave_penalty(user, now)
    return round(1 - p["pct"] / 100, 6) if p else 1.0


LIMIT_DETAIL = "boosters_limit"          # the app shows «Одновременно могут работать только 2 усилителя»


def resource_buffs(user: Optional[Dict[str, Any]], business: Optional[Dict[str, Any]] = None,
                   wearing: Optional[set] = None) -> List[Dict[str, Any]]:
    """Every buff that works like a tier-3 one: the active tier-3 buffs (users.active_resource_buffs) and the buffs of
    the skins the player owns (skin_perks.py — users.skin_perks; they have an end far away and are NOT boosters, so
    active_effects / the 2-slot limit above never count them). Readers apply the effects as for tier-3 buffs.
    A skin's business buff counts only for the business it stands on: pass `business` where one business is counted
    (production, wear, repair, its card); account readers (sale tax, withdrawal) pass `wearing` — skin_perks.skin_buffs."""
    import skin_perks
    return [b for b in ((user or {}).get("active_resource_buffs") or []) if isinstance(b, dict)] + \
        skin_perks.skin_buffs(user, business, wearing)
