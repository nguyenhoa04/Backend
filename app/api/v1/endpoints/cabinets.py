from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminOrOperatorUserDep, CurrentAdminUserDep, CurrentUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.cabinet import (
    CabinetCreateRequest,
    CabinetDeviceCredentialsResponse,
    CabinetListResponse,
    CabinetResponse,
)
from app.schemas.admin_inventory import CabinetInventoryResponse
from app.schemas.common import ErrorEnvelopeResponse
from app.services.admin_inventory_service import AdminInventoryService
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
def create_cabinet(
    payload: CabinetCreateRequest,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> CabinetResponse:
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
    _: CurrentAdminOrOperatorUserDep,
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
    "/code/{cabinet_code}/inventory",
    response_model=CabinetInventoryResponse,
    summary="Get cabinet product catalog",
    description="List the products, prices, weights, and available quantities configured for a cabinet.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_cabinet_inventory_by_code(
    cabinet_code: str,
    db: DBSessionDep,
    _: CurrentUserDep,
) -> CabinetInventoryResponse:
    cabinet_service = CabinetService(db)
    try:
        cabinet = cabinet_service.get_cabinet_by_code(cabinet_code)
        _, items, has_active_session = AdminInventoryService(db).list_cabinet_inventory(
            cabinet.id,
            active_products_only=True,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return CabinetInventoryResponse(
        cabinet_id=cabinet.id,
        cabinet_code=cabinet.cabinet_code,
        cabinet_name=cabinet.name,
        cabinet_status=cabinet.status,
        has_active_session=has_active_session,
        items=items,
    )


@router.get(
    "/{cabinet_id}",
    response_model=CabinetResponse,
    summary="Get cabinet by ID",
    description="Retrieve a cabinet by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_cabinet_by_id(
    cabinet_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
) -> CabinetResponse:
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
def rotate_device_credentials(
    cabinet_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> CabinetDeviceCredentialsResponse:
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
