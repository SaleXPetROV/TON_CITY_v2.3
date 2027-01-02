"""WebSockets (game, chat, support), who is online, treasury, maintenance mode."""
import os
import asyncio
from typing import Optional
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, WebSocket, Body, Depends, WebSocketDisconnect
from pydantic import BaseModel

from core.dtutils import to_aware
from core import presence
from core.ttl_cache import cached
from core.auth_tokens import decode_access_token as _decode_access_token, find_user_by_sub as _find_user_by_sub
from chat_handler import chat_websocket_handler
from support_handler import support_agent_ws_handler, support_user_ws_handler
from api.access import get_admin_user, get_current_user
from api.base import ALGORITHM, SECRET_KEY, db, logger, manager
from api.models import User

root = APIRouter()
api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


# F36: per-IP concurrent WebSocket connection limit. Protects against a client
# opening thousands of WS connections to exhaust FDs/memory. In-memory only —
# resets on backend restart (acceptable for anti-abuse).
_WS_MAX_PER_IP = int(os.environ.get("WS_MAX_PER_IP", "50"))
_ws_ip_counter: dict = {}


def _ws_client_ip(websocket: WebSocket) -> str:
    # same trusted rule as the HTTP rate limits (ip_watch): the left part of X-Forwarded-For is client-controlled
    try:
        import ip_watch as _ipw
        ip = _ipw._ip_from_scope(websocket.scope)
        if ip:
            return ip
    except Exception:
        pass
    return (websocket.client.host if websocket.client else "unknown")


async def _ws_accept_or_reject(websocket: WebSocket) -> bool:
    ip = _ws_client_ip(websocket)
    current = _ws_ip_counter.get(ip, 0)
    if current >= _WS_MAX_PER_IP:
        try:
            await websocket.close(code=1013, reason="too many connections")
        except Exception:
            pass
        logger.warning(f"[WS] rejected {ip}: {current} active >= {_WS_MAX_PER_IP}")
        return False
    _ws_ip_counter[ip] = current + 1
    return True


def _ws_release(websocket: WebSocket) -> None:
    ip = _ws_client_ip(websocket)
    current = _ws_ip_counter.get(ip, 0)
    if current <= 1:
        _ws_ip_counter.pop(ip, None)
    else:
        _ws_ip_counter[ip] = current - 1


async def _ws_token_from_first_message(websocket: WebSocket):
    """F8: accept the socket and read the auth token from the first frame
    ({"action":"auth","token":"..."}) instead of the query string, so the JWT
    never lands in nginx access logs / browser history / Referer.
    Returns the token string, or None (socket already closed) on failure.
    """
    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_json(), timeout=10)
    except Exception:
        try:
            await websocket.close(code=4001, reason="auth timeout")
        except Exception:
            pass
        return None
    if isinstance(raw, dict) and raw.get("action") == "auth" and raw.get("token"):
        return raw.get("token")
    try:
        await websocket.close(code=4001, reason="auth frame required")
    except Exception:
        pass
    return None


@root.websocket("/api/support/ws/user")
async def support_user_ws(websocket: WebSocket, token: str = None):
    if not await _ws_accept_or_reject(websocket):
        return
    pre_accepted = False
    if not token:
        token = await _ws_token_from_first_message(websocket)
        if not token:
            _ws_release(websocket)
            return
        pre_accepted = True
    try:
        await support_user_ws_handler(websocket, token, pre_accepted=pre_accepted)
    finally:
        _ws_release(websocket)


@root.websocket("/api/support/ws/agent")
async def support_agent_ws(websocket: WebSocket, token: str = None):
    if not await _ws_accept_or_reject(websocket):
        return
    pre_accepted = False
    if not token:
        token = await _ws_token_from_first_message(websocket)
        if not token:
            _ws_release(websocket)
            return
        pre_accepted = True
    try:
        await support_agent_ws_handler(websocket, token, pre_accepted=pre_accepted)
    finally:
        _ws_release(websocket)


# Alias endpoints under /api/ws/* — production nginx commonly only enables
# the WebSocket Upgrade headers on `location /api/ws/` (because that's the
# canonical path of the legacy game WS). The new support WebSocket lives
# at /api/support/ws/* and is silently downgraded to HTTP, which makes
# FastAPI's WS endpoint return 404 to the browser. These aliases let the
# frontend pick a path that nginx ALREADY upgrades, so the support panel
# works on existing VPS installations without nginx edits.
@root.websocket("/api/ws/support/user")
async def support_user_ws_alias(websocket: WebSocket, token: str = None):
    if not await _ws_accept_or_reject(websocket):
        return
    pre_accepted = False
    if not token:
        token = await _ws_token_from_first_message(websocket)
        if not token:
            _ws_release(websocket)
            return
        pre_accepted = True
    try:
        await support_user_ws_handler(websocket, token, pre_accepted=pre_accepted)
    finally:
        _ws_release(websocket)


@root.websocket("/api/ws/support/agent")
async def support_agent_ws_alias(websocket: WebSocket, token: str = None):
    if not await _ws_accept_or_reject(websocket):
        return
    pre_accepted = False
    if not token:
        token = await _ws_token_from_first_message(websocket)
        if not token:
            _ws_release(websocket)
            return
        pre_accepted = True
    try:
        await support_agent_ws_handler(websocket, token, pre_accepted=pre_accepted)
    finally:
        _ws_release(websocket)


# Chat. Must stay above the game socket: `/api/ws/{user_id}` matches `/api/ws/chat` too, and the first route wins.
@root.websocket("/api/ws/chat")
async def websocket_chat_endpoint(websocket: WebSocket, token: str = None):
    """WebSocket endpoint for real-time chat.

    F8: token may be supplied either via the (legacy) query string or, if
    absent, via the first {"action":"auth","token":"..."} frame.
    """
    if not await _ws_accept_or_reject(websocket):
        return
    pre_accepted = False
    if not token:
        token = await _ws_token_from_first_message(websocket)
        if not token:
            _ws_release(websocket)
            return
        pre_accepted = True
    try:
        await chat_websocket_handler(websocket, token, pre_accepted=pre_accepted)
    finally:
        _ws_release(websocket)


# ==================== WEBSOCKET ====================

async def _ws_user_from_token(tok: Optional[str]):
    """The account behind a LOGIN token (not revoked, unambiguous), or None."""
    if not tok:
        return None
    try:
        payload = _decode_access_token(tok, SECRET_KEY, ALGORITHM)
    except Exception:
        return None
    from core.token_revocation import is_revoked as _is_revoked
    if await _is_revoked(db, payload):
        return None
    return await _find_user_by_sub(db, payload.get("sub"),
                                   {"_id": 0, "id": 1, "email": 1, "wallet_address": 1, "raw_address": 1, "username": 1})


@root.websocket("/api/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: str):
    # The personal socket carries the player's OWN notifications → only that player may open it.
    # Auth: the first frame {"action":"auth","token":"…"} (the token never goes into the URL) or the
    # httpOnly access_token cookie; the key in the path must be one of the account's identifiers.
    if not await _ws_accept_or_reject(websocket):
        return
    try:
        await websocket.accept()
        try:
            first = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        except Exception:
            first = None
        tok = first.get("token") if isinstance(first, dict) and first.get("action") == "auth" else None
        user = await _ws_user_from_token(tok or websocket.cookies.get("access_token"))
        keys = {str(user[k]) for k in ("id", "email", "wallet_address", "raw_address", "username") if user and user.get(k)}
        if not user or user_id not in keys:
            try:
                await websocket.close(code=4003, reason="unauthorized")
            except Exception:
                pass
            return
        await _personal_socket_loop(websocket, user_id, user.get("id") or user_id)
    finally:
        _ws_release(websocket)


async def _personal_socket_loop(websocket: WebSocket, user_id: str, account_id: str):
    manager.active_connections[user_id] = websocket     # (already accepted above)
    await presence.touch(db, account_id)
    try:
        while True:
            data = await websocket.receive_json()
            
            if data.get("type") == "ping":
                await presence.touch(db, account_id)
                await websocket.send_json({"type": "pong"})
            
            elif data.get("type") == "subscribe_plot":
                # Subscribe to plot updates
                pass
            
    except WebSocketDisconnect:
        pass
    finally:
        # forget the socket only if it is still OURS (a newer tab may have replaced it)
        if manager.active_connections.get(user_id) is websocket:
            manager.disconnect(user_id)

# ==================== ONLINE STATS ====================

@api_router.get("/stats/online")
async def get_online_stats():
    """Get online users count (users active in last 5 minutes)"""
    return {"online_count": await cached("online_count", 5, lambda: presence.online_count(db), owner=db)}

@api_router.post("/stats/heartbeat")
async def heartbeat(payload: dict = Body(default=None), current_user: User = Depends(get_current_user)):
    """Update user's presence. Accepts optional body {"source": "web"|"telegram"}
    so the admin online counter can split web vs Telegram mini-app users."""
    src = "web"
    try:
        if payload and str(payload.get("source", "")).lower() == "telegram":
            src = "telegram"
    except Exception:
        src = "web"
    # Canonical user key (prefer stable uuid id).
    uid = getattr(current_user, "id", None) or getattr(current_user, "wallet_address", None) \
        or getattr(current_user, "email", None) or getattr(current_user, "username", None)
    try:
        await presence.touch(db, uid, src, telegram_chat_id=getattr(current_user, "telegram_chat_id", None))
    except Exception as _e:
        logger.warning(f"heartbeat: presence update failed: {_e}")
    return {"status": "ok", "source": src}

# ==================== TREASURY STATS ====================

@admin_router.get("/treasury-health")
async def get_treasury_health(admin: User = Depends(get_admin_user)):
    """Get detailed treasury health for warnings"""
    stats = await db.admin_stats.find_one({"type": "treasury"}, {"_id": 0})
    
    # Get pending withdrawals amount
    pending_withdrawals = await db.transactions.find({
        "tx_type": "withdrawal",
        "status": "pending"
    }, {"_id": 0, "amount_ton": 1}).to_list(100)
    
    pending_amount = sum(w.get("amount_ton", 0) for w in pending_withdrawals)
    
    # Get first transaction date to calculate days active
    first_tx = await db.transactions.find_one({}, {"_id": 0, "created_at": 1}, sort=[("created_at", 1)])
    days_active = 1
    if first_tx and first_tx.get("created_at"):
        try:
            first_date = datetime.fromisoformat(first_tx["created_at"].replace('Z', '+00:00'))
            days_active = max(1, (datetime.now(timezone.utc) - first_date).days)
        except Exception:
            pass
    
    return {
        "plot_sales_income": stats.get("plot_sales_income", 0) if stats else 0,
        "building_sales_income": stats.get("building_sales_income", 0) if stats else 0,
        "total_tax": stats.get("total_tax", 0) if stats else 0,
        "withdrawal_fees": stats.get("withdrawal_fees", 0) if stats else 0,
        "total_withdrawals": stats.get("total_withdrawals", 0) if stats else 0,
        "total_deposits": stats.get("total_deposits", 0) if stats else 0,
        "pending_withdrawals_amount": pending_amount,
        "pending_withdrawals_count": len(pending_withdrawals),
        "days_active": days_active
    }

# ==================== MAINTENANCE MODE ====================

class MaintenanceRequest(BaseModel):
    enabled: bool
    scheduled_at: Optional[str] = None  # ISO datetime string for scheduled maintenance

@admin_router.get("/maintenance")
async def get_maintenance_status():
    """Get current maintenance status - public endpoint"""
    maintenance = await db.admin_stats.find_one({"type": "maintenance"}, {"_id": 0})
    if not maintenance:
        return {"enabled": False, "scheduled_at": None, "started_at": None}
    return {
        "enabled": maintenance.get("enabled", False),
        "scheduled_at": maintenance.get("scheduled_at"),
        "started_at": maintenance.get("started_at"),
        "message": maintenance.get("message", "Технические работы")
    }

@admin_router.post("/maintenance")
async def set_maintenance_mode(request: MaintenanceRequest, admin: User = Depends(get_admin_user)):
    """Enable/disable maintenance mode"""
    now = datetime.now(timezone.utc).isoformat()
    
    update_data = {
        "type": "maintenance",
        "enabled": request.enabled,
        "updated_at": now,
        "updated_by": admin.wallet_address or admin.email
    }
    
    if request.enabled:
        if request.scheduled_at:
            update_data["scheduled_at"] = request.scheduled_at
            update_data["started_at"] = None
            logger.info(f"Maintenance scheduled for {request.scheduled_at} by {admin.username}")
        else:
            update_data["scheduled_at"] = None
            update_data["started_at"] = now
            logger.info(f"Maintenance started NOW by {admin.username}")
    else:
        update_data["scheduled_at"] = None
        update_data["started_at"] = None
        update_data["ended_at"] = now
        logger.info(f"Maintenance ended by {admin.username}")
    
    await db.admin_stats.update_one(
        {"type": "maintenance"},
        {"$set": update_data},
        upsert=True
    )
    
    return {"status": "ok", "maintenance": update_data}
