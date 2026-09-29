from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.admin_inventory import (
    CabinetInventoryResponse,
    CabinetRefillLogListResponse,
    CabinetRefillLogResponse,
    CabinetRefillRequest,
    CabinetRefillResponse,
)
from app.schemas.common import ErrorEnvelopeResponse
from app.services.admin_inventory_service import AdminInventoryService


router = APIRouter()


@router.get(
    "/{cabinet_id}/inventory",
    response_model=CabinetInventoryResponse,
    summary="Get cabinet inventory",
    description="List the current inventory for a cabinet in the admin refill flow.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_cabinet_inventory(
    cabinet_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> CabinetInventoryResponse:
    service = AdminInventoryService(db)
    try:
        cabinet, items, has_active_session = service.list_cabinet_inventory(cabinet_id)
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


@router.post(
    "/{cabinet_id}/refill",
    response_model=CabinetRefillResponse,
    summary="Refill cabinet inventory",
    description="Add stock to one cabinet and write a refill audit log. Refill is blocked while an active shopping session exists.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def refill_cabinet_inventory(
    cabinet_id: UUID,
    payload: CabinetRefillRequest,
    db: DBSessionDep,
    admin_user: CurrentAdminUserDep,
) -> CabinetRefillResponse:
    service = AdminInventoryService(db)
    try:
        refill_log, result_items = service.refill_cabinet_inventory(cabinet_id, payload, admin_user)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return CabinetRefillResponse(
        refill_log_id=refill_log.id,
        cabinet_id=refill_log.cabinet_id,
        cabinet_code=refill_log.cabinet.cabinet_code,
        message="Cabinet refill completed successfully.",
        items=result_items,
        created_at=refill_log.created_at,
    )


@router.get(
    "/{cabinet_id}/refill-logs",
    response_model=CabinetRefillLogListResponse,
    summary="List cabinet refill logs",
    description="List refill audit logs for a cabinet with simple offset/limit pagination.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def list_cabinet_refill_logs(
    cabinet_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> CabinetRefillLogListResponse:
    service = AdminInventoryService(db)
    try:
        _, logs = service.list_refill_logs(cabinet_id, offset=offset, limit=limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return CabinetRefillLogListResponse(
        items=[
            CabinetRefillLogResponse(
                id=log.id,
                cabinet_id=log.cabinet_id,
                admin_user_id=log.admin_user_id,
                admin_user_name=log.admin_user.full_name if log.admin_user else None,
                note=log.note,
                items=log.items,
                created_at=log.created_at,
                updated_at=log.updated_at,
            )
            for log in logs
        ],
        total=len(logs),
        limit=limit,
        offset=offset,
    )
