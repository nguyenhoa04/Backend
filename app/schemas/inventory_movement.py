from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class InventoryMovementResponse(BaseModel):
    id: UUID
    cabinet_id: UUID
    cabinet_code: str
    cabinet_name: str
    cabinet_inventory_id: UUID | None
    product_id: UUID
    product_sku: str
    product_name: str
    product_unit: str
    session_id: UUID | None
    order_id: UUID | None
    refill_log_id: UUID | None
    actor_user_id: UUID | None
    actor_user_name: str | None
    movement_type: str
    quantity_delta: int
    quantity_before: int
    quantity_after: int
    reference_code: str | None
    reason: str | None
    created_at: datetime
    updated_at: datetime


class InventoryMovementListResponse(BaseModel):
    items: list[InventoryMovementResponse]
    total: int
    total_quantity_in: int
    total_quantity_out: int
    limit: int
    offset: int
