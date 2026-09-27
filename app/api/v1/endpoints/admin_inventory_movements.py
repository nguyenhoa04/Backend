from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.inventory_movement import (
    InventoryMovementListResponse,
    InventoryMovementResponse,
)
from app.services.inventory_movement_service import InventoryMovementService


router = APIRouter()


@router.get(
    "",
    response_model=InventoryMovementListResponse,
    summary="List inventory movements",
    description="Read the inventory audit trail with filters and pagination.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def list_inventory_movements(
    db: DBSessionDep,
    _: CurrentAdminUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    cabinet_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    movement_type: str | None = Query(default=None, max_length=30),
    search: str | None = Query(default=None, max_length=255),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
) -> InventoryMovementListResponse:
    service = InventoryMovementService(db)
    try:
        movements, total, quantity_in, quantity_out = service.list_movements(
            offset=offset,
            limit=limit,
            cabinet_id=cabinet_id,
            product_id=product_id,
            movement_type=movement_type,
            search=search,
            created_from=created_from,
            created_to=created_to,
        )
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return InventoryMovementListResponse(
        items=[
            InventoryMovementResponse(
                id=movement.id,
                cabinet_id=movement.cabinet_id,
                cabinet_code=movement.cabinet.cabinet_code,
                cabinet_name=movement.cabinet.name,
                cabinet_inventory_id=movement.cabinet_inventory_id,
                product_id=movement.product_id,
                product_sku=movement.product.sku,
                product_name=movement.product.name,
                product_unit=movement.product.unit,
                session_id=movement.session_id,
                order_id=movement.order_id,
                refill_log_id=movement.refill_log_id,
                actor_user_id=movement.actor_user_id,
                actor_user_name=(
                    movement.actor_user.full_name if movement.actor_user is not None else None
                ),
                movement_type=movement.movement_type,
                quantity_delta=movement.quantity_delta,
                quantity_before=movement.quantity_before,
                quantity_after=movement.quantity_after,
                reference_code=movement.reference_code,
                reason=movement.reason,
                created_at=movement.created_at,
                updated_at=movement.updated_at,
            )
            for movement in movements
        ],
        total=total,
        total_quantity_in=quantity_in,
        total_quantity_out=quantity_out,
        limit=limit,
        offset=offset,
    )
