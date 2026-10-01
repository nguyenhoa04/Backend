from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from uuid import UUID

from fastapi import WebSocket

from app.schemas.temp_cart_telemetry import TempCartTelemetryResponse
from app.schemas.session_lifecycle import SessionLifecycleResponse

logger = logging.getLogger(__name__)


class SessionCartRealtimeService:
    """Fan out temporary-cart snapshots to connected app clients.

    This in-process connection registry matches the project's current
    single-worker Uvicorn deployment. If the backend is later run with more
    than one worker, the same event payload can be relayed through Redis
    Pub/Sub without changing the WebSocket contract used by Flutter.
    """

    def __init__(self) -> None:
        self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lifecycle_connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def subscribe(self, session_id: UUID, websocket: WebSocket, *, include_lifecycle: bool = False) -> None:
        async with self._lock:
            self._connections[session_id].add(websocket)
            if include_lifecycle:
                self._lifecycle_connections[session_id].add(websocket)

    async def unsubscribe(self, session_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            subscribers = self._connections.get(session_id)
            if subscribers is None:
                return
            subscribers.discard(websocket)
            lifecycle = self._lifecycle_connections.get(session_id)
            if lifecycle is not None:
                lifecycle.discard(websocket)
                if not lifecycle:
                    self._lifecycle_connections.pop(session_id, None)
            if not subscribers:
                self._connections.pop(session_id, None)

    async def broadcast(
        self,
        snapshot: TempCartTelemetryResponse,
        *,
        event_type: str = "temp_cart.updated",
    ) -> None:
        event = {
            "type": event_type,
            "session_id": str(snapshot.session_id),
            "cart": snapshot.model_dump(mode="json"),
            "data": snapshot.model_dump(mode="json"),
        }
        await self._broadcast_event(snapshot.session_id, event)

    async def broadcast_lifecycle(self, snapshot: SessionLifecycleResponse) -> None:
        logger.info(
            "SESSION_STATUS_BROADCAST session=%s status=%s session_status=%s order=%s payment=%s",
            snapshot.session_id, snapshot.status, snapshot.session_status,
            snapshot.order_id, snapshot.payment_status,
        )
        await self._broadcast_event(snapshot.session_id, {
            "type": "session.status", "session_id": str(snapshot.session_id),
            "data": snapshot.model_dump(mode="json"),
        }, lifecycle_only=True)

    async def _broadcast_event(self, session_id: UUID, event: dict, *, lifecycle_only: bool = False) -> None:
        async with self._lock:
            registry = self._lifecycle_connections if lifecycle_only else self._connections
            subscribers = tuple(registry.get(session_id, ()))
        disconnected: list[WebSocket] = []
        for websocket in subscribers:
            try:
                await websocket.send_json(event)
            except Exception:
                disconnected.append(websocket)

        for websocket in disconnected:
            await self.unsubscribe(session_id, websocket)


session_cart_realtime = SessionCartRealtimeService()
