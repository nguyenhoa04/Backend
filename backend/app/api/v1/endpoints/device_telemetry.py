from uuid import UUID
import logging
from sqlalchemy import select, update

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminOrOperatorUserDep, CurrentDeviceCabinetDep, CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner_or_staff
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse, MessageResponse
from app.schemas.device_telemetry import (
    DeviceTelemetryRawListResponse,
    HardwareStatusTelemetryRequest,
    LatestCabinetTelemetryResponse,
    WeightTelemetryRequest,
)
from app.schemas.temp_cart_telemetry import (
    TempCartTelemetryRequest,
    TempCartTelemetryResponse,
)
from app.repositories.session_repository import SessionRepository
from app.services.cabinet_service import CabinetService
from app.services.cart_inventory_service import CartInventoryService
from app.services.device_telemetry_store import device_telemetry_store
from app.services.device_telemetry_service import DeviceTelemetryService
from app.services.live_cache_service import LiveCacheService
from app.services.session_cart_snapshot_service import SessionCartSnapshotService
from app.services.session_cart_realtime import session_cart_realtime
from app.services.session_cart_service import SessionCartService
from app.services.temp_cart_telemetry_store import temp_cart_telemetry_store
from app.services.session_lifecycle_service import SessionLifecycleService
from app.models.shopping_session import ShoppingSession
from app.models.session_cart import SessionCart


router = APIRouter()
logger = logging.getLogger(__name__)


@router.post(
    "/hardware-status",
    response_model=MessageResponse,
    summary="Upsert latest cabinet hardware status",
    description="Accept the latest hardware status from Raspberry Pi and keep the newest snapshot in memory for demo monitoring.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        401: {"model": ErrorEnvelopeResponse},
    },
)
async def post_hardware_status(
    payload: HardwareStatusTelemetryRequest,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> MessageResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cabinet-bound device authentication is required for telemetry.",
        )

    try:
        DeviceTelemetryService(db).persist_hardware_status(
            cabinet_id=device_cabinet.id,
            payload=payload,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    latest = device_telemetry_store.upsert_hardware_status(
        cabinet_id=device_cabinet.id,
        payload=payload,
    )
    live_cache = LiveCacheService()
    live_cache.set_latest_hardware_status(device_cabinet.id, latest)
    live_cache.set_device_heartbeat(device_cabinet.id, latest)
    if payload.session_id and payload.sync_state in {"finalizing", "final_vision_pending", "review_required"}:
        await session_cart_realtime.broadcast_lifecycle(SessionLifecycleService(db).get(payload.session_id))
    return MessageResponse(message="Hardware status accepted.")


@router.post(
    "/weight",
    response_model=MessageResponse,
    summary="Upsert latest cabinet weight",
    description="Accept the latest raw weight from Raspberry Pi and keep the newest snapshot in memory for demo monitoring.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        401: {"model": ErrorEnvelopeResponse},
    },
)
def post_weight(
    payload: WeightTelemetryRequest,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> MessageResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cabinet-bound device authentication is required for telemetry.",
        )

    try:
        DeviceTelemetryService(db).persist_weight(
            cabinet_id=device_cabinet.id,
            payload=payload,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    latest = device_telemetry_store.upsert_weight(
        cabinet_id=device_cabinet.id,
        payload=payload,
    )
    LiveCacheService().set_latest_weight(device_cabinet.id, latest)
    return MessageResponse(message="Weight telemetry accepted.")


@router.post(
    "/temp-cart",
    response_model=MessageResponse,
    summary="Upsert latest temporary cart",
    description="Accept the latest temporary cart snapshot inferred on Raspberry Pi and keep the newest snapshot in memory for app monitoring.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
async def post_temp_cart(
    payload: TempCartTelemetryRequest,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> MessageResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cabinet-bound device authentication is required for telemetry.",
        )

    from app.services.session_reset_guard import ensure_session_not_reset
    try:
        session = ensure_session_not_reset(db, payload.session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shopping session not found.",
        )
    if session.cabinet_id != device_cabinet.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Shopping session does not belong to the authenticated cabinet.",
        )

    try:
        # The session lock is shared with product-event transactions. Once
        # events own this cart, a delayed fallback snapshot cannot overwrite it.
        db.scalar(select(ShoppingSession).where(ShoppingSession.id == payload.session_id).with_for_update())
        # SQLite ignores FOR UPDATE. Reserve its writer before inspecting the
        # projection, as product/final writers do, so concurrent delayed fallback
        # delivery cannot read an old source and overwrite a committed event cart.
        db.execute(update(ShoppingSession).where(ShoppingSession.id == payload.session_id)
                   .values(checkout_version=ShoppingSession.checkout_version, updated_at=ShoppingSession.updated_at))
        payload = CartInventoryService(db).normalize_temp_cart(device_cabinet.id, payload)
        cart = db.scalar(select(SessionCart).where(SessionCart.session_id == payload.session_id))
        if cart is not None and cart.source == "pi_event":
            existing = {item.sku_snapshot: item.quantity for item in cart.items}
            proposed = {item.sku: item.quantity for item in payload.items if item.quantity}
            if existing != proposed:
                raise ConflictError("Fallback temp-cart conflicts with authoritative product interactions.")
            SessionCartSnapshotService(db).create_from_temp_cart(payload, source="pi_fallback")
            db.commit()
            temp_cart_telemetry_store.clear_session(payload.session_id)
            logger.info("TEMP_CART_FALLBACK_ACCEPTED session=%s broadcast=false", payload.session_id)
            return MessageResponse(message="Fallback cart snapshot accepted; product interactions remain authoritative.")
        SessionCartSnapshotService(db).create_from_temp_cart(payload, source="pi")
        SessionCartService(db).upsert_from_temp_cart(payload, source="pi")
        db.commit()
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    latest = SessionCartService(db).get_response(payload.session_id) or temp_cart_telemetry_store.upsert(payload)
    LiveCacheService().set_latest_temp_cart(payload.session_id, latest)
    await session_cart_realtime.broadcast(latest)
    return MessageResponse(message="Temporary cart accepted.")


@router.get(
    "/sessions/{session_id}/raw",
    response_model=DeviceTelemetryRawListResponse,
    summary="List raw device telemetry for session",
    description="List persisted raw telemetry rows associated with a shopping session for audit/debugging.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        403: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def list_raw_telemetry_for_session(
    session_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> DeviceTelemetryRawListResponse:
    try:
        items, total = DeviceTelemetryService(db).list_by_session_id(session_id, offset=offset, limit=limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return DeviceTelemetryRawListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/devices/{device_id}/raw",
    response_model=DeviceTelemetryRawListResponse,
    summary="List raw device telemetry for device",
    description="List persisted raw telemetry rows for a cabinet/device UUID. In the current model the cabinet ID is the device identifier.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        403: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def list_raw_telemetry_for_device(
    device_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> DeviceTelemetryRawListResponse:
    try:
        items, total = DeviceTelemetryService(db).list_by_cabinet_id(device_id, offset=offset, limit=limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return DeviceTelemetryRawListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/cabinets/{cabinet_id}/latest",
    response_model=LatestCabinetTelemetryResponse,
    summary="Get latest cabinet telemetry",
    description="Return the latest in-memory telemetry snapshot for a cabinet together with an estimated item match based on raw weight.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_latest_cabinet_telemetry(
    cabinet_id: UUID,
    _: CurrentUserDep,
) -> LatestCabinetTelemetryResponse:
    snapshot = device_telemetry_store.get_latest(cabinet_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No telemetry found for this cabinet yet.",
        )
    return snapshot


@router.get(
    "/cabinet-codes/{cabinet_code}/latest",
    response_model=LatestCabinetTelemetryResponse,
    summary="Get latest cabinet telemetry by cabinet code",
    description="Return the latest in-memory telemetry snapshot for a cabinet code. Useful for raw-weight demo screens that do not depend on an active session.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_latest_cabinet_telemetry_by_code(
    cabinet_code: str,
    db: DBSessionDep,
    _: CurrentUserDep,
) -> LatestCabinetTelemetryResponse:
    cabinet = CabinetService(db).cabinet_repository.get_by_code(cabinet_code)
    if cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cabinet not found.",
        )

    snapshot = device_telemetry_store.get_latest(cabinet.id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No telemetry found for this cabinet yet.",
        )
    return snapshot


@router.get(
    "/sessions/{session_id}/temp-cart",
    response_model=TempCartTelemetryResponse,
    summary="Get latest temporary cart for session",
    description="Return the latest in-memory temporary cart snapshot pushed from Raspberry Pi for the session.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_latest_temp_cart_for_session(
    session_id: UUID,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> TempCartTelemetryResponse:
    session = SessionRepository(db).get_by_id(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shopping session not found.",
        )
    ensure_owner_or_staff(
        owner_id=session.user_id,
        current_user=current_user,
        resource_name="shopping cart",
    )
    snapshot = SessionCartService(db).get_response(session_id)
    if snapshot is None:
        snapshot = temp_cart_telemetry_store.get_latest(session_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No temporary cart found for this session yet.",
        )
    return snapshot
