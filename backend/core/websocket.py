"""
WebSocket Connection Manager
"""
import asyncio
import json
from fastapi import WebSocket

from core import bus


async def send_to_all(sockets: dict, message: dict, timeout: float = 5.0) -> list:
    """One message to many sockets ({key: socket}): encoded once, sent in parallel (one slow client must not delay
    everybody else). Returns the keys of the sockets that failed."""
    text, failed = json.dumps(message, separators=(",", ":"), ensure_ascii=False, default=str), []

    async def one(key, websocket):
        try:
            async with asyncio.timeout(timeout):
                await websocket.send_text(text)
        except Exception:
            failed.append((key, websocket))

    items = list(sockets.items())
    for i in range(0, len(items), 500):                 # a pause between portions: requests go on meanwhile
        await asyncio.gather(*(one(k, w) for k, w in items[i:i + 500]))
        await asyncio.sleep(0)
    return [k for k, w in failed if sockets.get(k) is w]


class ConnectionManager:
    """The personal sockets of this process. A message also goes to the other processes (core/bus.py): the player's
    socket may be open there."""

    # A half-dead client socket can make send_json wait indefinitely, which used
    # to hold admin requests (withdrawal approval, buyouts) for minutes.
    SEND_TIMEOUT_S = 5.0

    def __init__(self):
        self.active_connections: dict = {}

    async def connect(self, websocket: WebSocket, user_id: str):
        await websocket.accept()
        self.active_connections[user_id] = websocket

    def disconnect(self, user_id: str):
        self.active_connections.pop(user_id, None)

    async def send_personal(self, message: dict, user_id: str):
        bus.publish("ws.personal", [user_id, message])
        await self._to_mine([user_id, message])

    async def _to_mine(self, item):
        user_id, message = item
        websocket = self.active_connections.get(user_id)
        if websocket:
            try:
                await asyncio.wait_for(websocket.send_json(message), timeout=self.SEND_TIMEOUT_S)
            except asyncio.TimeoutError:
                self.disconnect(user_id)
            except Exception:
                pass

    async def broadcast(self, message: dict):
        bus.publish("ws.all", message)
        await self.broadcast_here(message)

    async def broadcast_here(self, message: dict):
        """To the sockets of this process only (an event every process sees by itself)."""
        for key in await send_to_all(self.active_connections, message, self.SEND_TIMEOUT_S):
            self.disconnect(key)


# Global manager instance
manager = ConnectionManager()
bus.subscribe("ws.personal", manager._to_mine)
bus.subscribe("ws.all", manager.broadcast_here)
