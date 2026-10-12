from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from app.api.authorization import ensure_owner_or_staff
from app.api.deps import DBSessionDep
from app.core.security import decode_access_token
from app.models.user import UserStatus
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository
from app.services.session_cart_realtime import session_cart_realtime
from app.services.session_cart_service import SessionCartService
from app.services.temp_cart_telemetry_store import temp_cart_telemetry_store
from app.services.session_lifecycle_service import SessionLifecycleService
from app.services.session_balance_service import SessionBalanceService


router = APIRouter()


@router.websocket("/sessions/{session_id}/temp-cart")
async def watch_session_temp_cart(
    websocket: WebSocket,
    session_id: UUID,
    db: DBSessionDep,
) -> None:
    """Push the latest temporary cart to the owning app in real time.

    Authentication is deliberately sent as the first WebSocket message so the
    JWT is not exposed in URLs, proxy logs, or browser history.
    """

    await websocket.accept()

    try:
        try:
            message = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
        except asyncio.TimeoutError:
            await _reject(websocket, 4401, "Authentication timed out.")
            return
        except ValueError:
            await _reject(websocket, 4401, "Authentication message must be JSON.")
            return
        access_token = message.get("access_token") if isinstance(message, dict) else None
        message_type = message.get("type") if isinstance(message, dict) else None
        if message_type != "authenticate" or not isinstance(access_token, str):
            await _reject(websocket, 4401, "Authentication is required.")
            return

        try:
            token_payload = decode_access_token(access_token)
            user_id = UUID(str(token_payload["sub"]))
        except (KeyError, TypeError, ValueError):
            await _reject(websocket, 4401, "Invalid or expired access token.")
            return

        user = UserRepository(db).get_by_id(user_id)
        if user is None:
            await _reject(websocket, 4401, "User not found.")
            return
        if user.status != UserStatus.ACTIVE:
            await _reject(websocket, 4403, "User account is not active.")
            return

        session = SessionRepository(db).get_by_id(session_id)
        if session is None:
            await _reject(websocket, 4404, "Shopping session not found.")
            return
        try:
            ensure_owner_or_staff(
                owner_id=session.user_id,
                current_user=user,
                resource_name="shopping cart",
            )
        except HTTPException:
            await _reject(websocket, 4403, "You cannot access this shopping cart.")
            return

        include_lifecycle = message.get("include_lifecycle") is True
        include_balance = message.get("include_balance") is True
        await session_cart_realtime.subscribe(session_id, websocket, include_lifecycle=include_lifecycle, include_balance=include_balance)
        await websocket.send_json(
            {"type": "temp_cart.connected", "session_id": str(session_id)}
        )

        snapshot = SessionCartService(db).get_response(session_id)
        if snapshot is None:
            snapshot = temp_cart_telemetry_store.get_latest(session_id)
        if snapshot is not None:
            await websocket.send_json(
                {
                    "type": "temp_cart.snapshot",
                    "data": snapshot.model_dump(mode="json"),
                }
            )

        if include_lifecycle:
            lifecycle = SessionLifecycleService(db).get(session_id)
            await websocket.send_json({
                "type": "session.status.snapshot", "session_id": str(session_id),
                "data": lifecycle.model_dump(mode="json"),
            })

        if include_balance:
            await websocket.send_json({"type": "session.balance.snapshot",
                "data": SessionBalanceService(db).get(session_id).model_dump(mode="json")})
        db.rollback()  # Do not retain a database read transaction for the socket lifetime.

        while True:
            incoming = await websocket.receive_json()
            if isinstance(incoming, dict) and incoming.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except (ValueError, WebSocketDisconnect):
        pass
    finally:
        await session_cart_realtime.unsubscribe(session_id, websocket)


async def _reject(websocket: WebSocket, code: int, reason: str) -> None:
    await websocket.send_json({"type": "error", "message": reason})
    await websocket.close(code=code, reason=reason)
