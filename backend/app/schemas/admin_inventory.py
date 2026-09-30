from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.cabinet import CabinetStatus
from app.schemas.common import ORMBaseSchema


class CabinetInventoryItemResponse(ORMBaseSchema):
    id: UUID
    cabinet_id: UUID
    sku: str
    product_name: str
    unit_price: Decimal
    unit_weight_grams: float
    quantity: int
    created_at: datetime
    updated_at: datetime


class CabinetInventoryResponse(BaseModel):
    cabinet_id: UUID
    cabinet_code: str
    cabinet_name: str
    cabinet_status: CabinetStatus
    has_active_session: bool
    items: list[CabinetInventoryItemResponse]


class RefillRequestItem(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    product_name: str = Field(min_length=1, max_length=255)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    unit_weight_grams: float = Field(ge=0)
    quantity_added: int = Field(gt=0)


class CabinetRefillRequest(BaseModel):
    items: list[RefillRequestItem] = Field(min_length=1)
    note: str | None = Field(default=None, max_length=500)


class CabinetRefillResultItem(BaseModel):
    sku: str
    product_name: str
    unit_price: Decimal
    unit_weight_grams: float
    quantity_before: int
    quantity_added: int
    quantity_after: int


class CabinetRefillResponse(BaseModel):
    refill_log_id: UUID
    cabinet_id: UUID
    cabinet_code: str
    success: bool = True
    message: str
    items: list[CabinetRefillResultItem]
    created_at: datetime


class CabinetRefillLogItemResponse(ORMBaseSchema):
    id: UUID
    sku: str
    product_name: str
    unit_price: Decimal
    quantity_added: int
    created_at: datetime
    updated_at: datetime


class CabinetRefillLogResponse(ORMBaseSchema):
    id: UUID
    cabinet_id: UUID
    admin_user_id: UUID
    admin_user_name: str | None = None
    note: str | None
    items: list[CabinetRefillLogItemResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class CabinetRefillLogListResponse(BaseModel):
    items: list[CabinetRefillLogResponse]
    total: int
    limit: int
    offset: int
