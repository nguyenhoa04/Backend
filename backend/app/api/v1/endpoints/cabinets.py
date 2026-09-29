from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.cabinet import (
    CabinetCreateRequest,
    CabinetDeviceCredentialsResponse,
    CabinetListResponse,
    CabinetResponse,
)
from app.schemas.common import ErrorEnvelopeResponse
from app.services.cabinet_service import CabinetService


router = APIRouter()


@router.post(
    "",
    response_model=CabinetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create cabinet",
    description="Create a cabinet record used by QR access, shopping sessions, and Raspberry Pi integration.",
    responses={
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def create_cabinet(payload: CabinetCreateRequest, db: DBSessionDep) -> CabinetResponse:
    service = CabinetService(db)
    try:
        return service.create_cabinet(payload)
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "",
    response_model=CabinetListResponse,
    summary="List cabinets",
    description="List cabinets with simple pagination for admin and demo setup views.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_cabinets(
    db: DBSessionDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> CabinetListResponse:
    service = CabinetService(db)
    try:
        cabinets, total = service.list_cabinets(offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return CabinetListResponse(items=cabinets, total=total, limit=limit, offset=offset)


@router.get(
    "/{cabinet_id}",
    response_model=CabinetResponse,
    summary="Get cabinet by ID",
    description="Retrieve a cabinet by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_cabinet_by_id(cabinet_id: UUID, db: DBSessionDep) -> CabinetResponse:
    service = CabinetService(db)
    try:
        return service.get_cabinet_by_id(cabinet_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/{cabinet_id}/rotate-device-credentials",
    response_model=CabinetDeviceCredentialsResponse,
    summary="Rotate cabinet device credentials",
    description="Generate a new Raspberry Pi device API key for a cabinet. The plain device key is returned only once in this response.",
    responses={
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
    },
)
def rotate_device_credentials(cabinet_id: UUID, db: DBSessionDep) -> CabinetDeviceCredentialsResponse:
    service = CabinetService(db)
    try:
        cabinet, raw_device_key = service.rotate_device_credentials(cabinet_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return CabinetDeviceCredentialsResponse(
        cabinet_id=cabinet.id,
        cabinet_code=cabinet.cabinet_code,
        device_code=cabinet.device_code or "",
        device_api_key=raw_device_key,
    )
