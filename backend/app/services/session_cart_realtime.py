from __future__ import annotations

import asyncio
import logging
from uuid import uuid4
import time
import json
from collections import defaultdict
from uuid import UUID
from weakref import WeakValueDictionary

from fastapi import WebSocket

from app.schemas.temp_cart_telemetry import TempCartTelemetryResponse
from app.schemas.session_lifecycle import SessionLifecycleResponse
from app.schemas.session_balance import SessionBalanceResponse

logger = logging.getLogger(__name__)
BACKEND_CLOCK_ID = str(uuid4())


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
        self._balance_connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()
        self._lifecycle_locks: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()
        self._lifecycle_positions: dict[WebSocket, tuple[int | None, str]] = {}

    async def subscribe(self, session_id: UUID, websocket: WebSocket, *, include_lifecycle: bool = False, include_balance: bool = False) -> None:
        async with self._lock:
            self._connections[session_id].add(websocket)
            if include_lifecycle:
                self._lifecycle_connections[session_id].add(websocket)
            if include_balance:
                self._balance_connections[session_id].add(websocket)

    async def unsubscribe(self, session_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            subscribers = self._connections.get(session_id)
            if subscribers is None:
                return
            subscribers.discard(websocket)
            self._lifecycle_positions.pop(websocket, None)
            balance = self._balance_connections.get(session_id)
            if balance is not None:
                balance.discard(websocket)
                if not balance:
                    self._balance_connections.pop(session_id, None)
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
        trace: dict | None = None,
    ) -> None:
        event = {
            "type": event_type,
            "session_id": str(snapshot.session_id),
            "cart": snapshot.model_dump(mode="json"),
            "data": snapshot.model_dump(mode="json"),
        }
        if trace:
            trace = {**trace, "websocket_broadcast_at_unix_ms": time.time() * 1000,
                     "websocket_broadcast_at_monotonic_ms": time.monotonic() * 1000,
                     "cart_version": snapshot.cart_version}
            event["trace"] = trace
            logger.info("LATENCY_RECORD %s", json.dumps(trace, sort_keys=True))
        started = time.perf_counter()
        subscribers = await self._broadcast_event(snapshot.session_id, event)
        logger.info(
            "WS_CART_BROADCAST session=%s quantity=%s updated_at=%s subscribers=%s",
            snapshot.session_id, snapshot.total_quantity, snapshot.updated_at.isoformat(), subscribers,
        )
        if trace:
            logger.info(
                "LATENCY_TRACE event=%s fusion_to_backend_ms=%s backend_ms=%s websocket_ms=%.3f total_ms=%s",
                trace.get("event_id"), trace.get("fusion_to_backend_ms"), trace.get("backend_ms"),
                (time.perf_counter() - started) * 1000,
                trace["websocket_broadcast_at_unix_ms"] - trace.get("physical_trigger_at_unix_ms", trace["websocket_broadcast_at_unix_ms"]),
            )

    async def broadcast_lifecycle(self, snapshot: SessionLifecycleResponse) -> None:
        # Serialize snapshot/live sends per session; each socket also remembers
        # its last durable revision so late publishers cannot regress state.
        async with self._lifecycle_locks.setdefault(snapshot.session_id, asyncio.Lock()):
            await self._broadcast_lifecycle(snapshot)

    async def subscribe_lifecycle_snapshot(self, session_id, websocket, snapshot_factory):
        async with self._lifecycle_locks.setdefault(session_id, asyncio.Lock()):
            snapshot = snapshot_factory()
            async with self._lock:
                self._lifecycle_connections[session_id].add(websocket)
            await asyncio.wait_for(self._send_lifecycle(websocket, {
                "type": "session.status.snapshot", "session_id": str(session_id),
                "data": snapshot.model_dump(mode="json"),
            }), timeout=0.25)

    async def _send_lifecycle(self, websocket, event):
        data = event["data"]
        version, timestamp = data.get("lifecycle_version"), data["updated_at"]
        previous = self._lifecycle_positions.get(websocket)
        if previous:
            old_version, old_timestamp = previous
            if ((old_version is not None and (version is None or version <= old_version))
                    or (old_version is None and version is None and timestamp <= old_timestamp)):
                return
        await websocket.send_json(event)
        self._lifecycle_positions[websocket] = version, timestamp

    async def _broadcast_lifecycle(self, snapshot: SessionLifecycleResponse) -> None:
        if snapshot.trace:
            stage = "websocket_receipt_broadcast" if snapshot.status == "completed" else "websocket_processing_broadcast"
            snapshot.trace = {**snapshot.trace, "session_id": str(snapshot.session_id),
                              "backend_clock_id": BACKEND_CLOCK_ID,
                              f"{stage}_at_unix_ms": time.time() * 1000,
                              f"{stage}_at_monotonic_ms": time.monotonic() * 1000}
            logger.info("CHECKOUT_RECORD %s", json.dumps(snapshot.trace, sort_keys=True))
        logger.info(
            "SESSION_STATUS_BROADCAST session=%s status=%s session_status=%s order=%s payment=%s",
            snapshot.session_id, snapshot.status, snapshot.session_status,
            snapshot.order_id, snapshot.payment_status,
        )
        await self._broadcast_event(snapshot.session_id, {
            "type": "session.status", "session_id": str(snapshot.session_id),
            "data": snapshot.model_dump(mode="json"),
        }, lifecycle_only=True)

    async def broadcast_balance(self, snapshot: SessionBalanceResponse) -> None:
        await self._broadcast_event(snapshot.session_id, {
            "type": "session.balance", "session_id": str(snapshot.session_id),
            "data": snapshot.model_dump(mode="json"),
        }, balance_only=True)

    async def _broadcast_event(self, session_id: UUID, event: dict, *, lifecycle_only: bool = False, balance_only: bool = False) -> int:
        async with self._lock:
            registry = self._balance_connections if balance_only else self._lifecycle_connections if lifecycle_only else self._connections
            subscribers = tuple(registry.get(session_id, ()))
        disconnected: list[WebSocket] = []
        async def deliver(websocket):
            try:
                send = self._send_lifecycle(websocket, event) if lifecycle_only else websocket.send_json(event)
                await asyncio.wait_for(send, timeout=0.25)
            except Exception:
                disconnected.append(websocket)
        await asyncio.gather(*(deliver(websocket) for websocket in subscribers))

        for websocket in disconnected:
            await self.unsubscribe(session_id, websocket)
            try:
                await asyncio.wait_for(websocket.close(code=1013, reason="Resynchronize session state"), timeout=0.25)
            except Exception:
                pass
        return len(subscribers)


session_cart_realtime = SessionCartRealtimeService()
