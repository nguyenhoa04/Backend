from __future__ import annotations

import asyncio
from collections import defaultdict
from uuid import UUID

from fastapi import WebSocket

from app.schemas.temp_cart_telemetry import TempCartTelemetryResponse


class SessionCartRealtimeService:
    """Fan out temporary-cart snapshots to connected app clients.

    This in-process connection registry matches the project's current
    single-worker Uvicorn deployment. If the backend is later run with more
    than one worker, the same event payload can be relayed through Redis
    Pub/Sub without changing the WebSocket contract used by Flutter.
    """

    def __init__(self) -> None:
        self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def subscribe(self, session_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections[session_id].add(websocket)

    async def unsubscribe(self, session_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            subscribers = self._connections.get(session_id)
            if subscribers is None:
                return
            subscribers.discard(websocket)
            if not subscribers:
                self._connections.pop(session_id, None)

    async def broadcast(
        self,
        snapshot: TempCartTelemetryResponse,
        *,
        event_type: str = "temp_cart.updated",
    ) -> None:
        async with self._lock:
            subscribers = tuple(self._connections.get(snapshot.session_id, ()))

        if not subscribers:
            return

        event = {
            "type": event_type,
            "session_id": str(snapshot.session_id),
            "cart": snapshot.model_dump(mode="json"),
            "data": snapshot.model_dump(mode="json"),
        }
        disconnected: list[WebSocket] = []
        for websocket in subscribers:
            try:
                await websocket.send_json(event)
            except Exception:
                disconnected.append(websocket)

        for websocket in disconnected:
            await self.unsubscribe(snapshot.session_id, websocket)


session_cart_realtime = SessionCartRealtimeService()
