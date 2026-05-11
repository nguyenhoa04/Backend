from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentDeviceCabinetDep, DBSessionDep
from app.schemas.common import ErrorEnvelopeResponse, MessageResponse
from app.schemas.device_telemetry import (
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
from app.services.device_telemetry_store import device_telemetry_store
from app.services.temp_cart_telemetry_store import temp_cart_telemetry_store


router = APIRouter()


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
def post_hardware_status(
    payload: HardwareStatusTelemetryRequest,
    device_cabinet: CurrentDeviceCabinetDep,
) -> MessageResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cabinet-bound device authentication is required for telemetry.",
        )

    device_telemetry_store.upsert_hardware_status(
        cabinet_id=device_cabinet.id,
        payload=payload,
    )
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
    device_cabinet: CurrentDeviceCabinetDep,
) -> MessageResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cabinet-bound device authentication is required for telemetry.",
        )

    device_telemetry_store.upsert_weight(
        cabinet_id=device_cabinet.id,
        payload=payload,
    )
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
def post_temp_cart(
    payload: TempCartTelemetryRequest,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> MessageResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cabinet-bound device authentication is required for telemetry.",
        )

    session = SessionRepository(db).get_by_id(payload.session_id)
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

    temp_cart_telemetry_store.upsert(payload)
    return MessageResponse(message="Temporary cart accepted.")


@router.get(
    "/cabinets/{cabinet_id}/latest",
    response_model=LatestCabinetTelemetryResponse,
    summary="Get latest cabinet telemetry",
    description="Return the latest in-memory telemetry snapshot for a cabinet together with an estimated item match based on raw weight.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_latest_cabinet_telemetry(cabinet_id: UUID) -> LatestCabinetTelemetryResponse:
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
def get_latest_temp_cart_for_session(session_id: UUID) -> TempCartTelemetryResponse:
    snapshot = temp_cart_telemetry_store.get_latest(session_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No temporary cart found for this session yet.",
        )
    return snapshot
