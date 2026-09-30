from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.shopping_session import ShoppingSessionStatus
from app.schemas.common import ORMBaseSchema
from app.schemas.order import OrderResponse


class FinalizeCartItem(BaseModel):
    product_id: UUID | None = None
    sku: str = Field(min_length=1, max_length=100)
    # The gateway may submit SKU + quantity only. Catalog-backed finalization
    # always replaces these compatibility fields with backend product data.
    name: str | None = Field(default=None, min_length=1, max_length=255)
    quantity: int = Field(gt=0)
    unit_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )


class FinalizeCartRequest(BaseModel):
    items: list[FinalizeCartItem] = Field(min_length=1)
    source: Optional[str] = Field(default=None, max_length=100)
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    note: Optional[str] = Field(default=None, max_length=500)


class ShoppingSessionResponse(ORMBaseSchema):
    id: UUID
    session_code: str
    user_id: UUID
    cabinet_id: UUID
    cabinet_code: str | None
    qr_token_id: UUID | None
    total_amount: Decimal
    status: ShoppingSessionStatus
    opened_at: datetime | None
    closed_at: datetime | None
    completed_at: datetime | None
    cancel_reason: str | None
    created_at: datetime
    updated_at: datetime


class ShoppingSessionCreate(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    cabinet_code: str


class OpenCabinetSessionRequest(BaseModel):
    cabinet_id: str = Field(min_length=1, max_length=50)


class OpenCabinetSessionResponse(BaseModel):
    session_id: UUID
    cabinet_id: str
    opened_at: datetime
    status: ShoppingSessionStatus


class ShoppingSessionListResponse(BaseModel):
    items: list[ShoppingSessionResponse]
    total: int
    limit: int
    offset: int


class CurrentShoppingSessionResponse(BaseModel):
    session: ShoppingSessionResponse | None


class FinalizeCartResponse(BaseModel):
    message: str
    session: ShoppingSessionResponse
    order: OrderResponse


class SessionCartSnapshotResponse(ORMBaseSchema):
    id: UUID
    session_id: UUID | None
    source: str
    items_json: list[dict]
    total_amount: Decimal
    confidence: Decimal | None
    review_required: bool
    created_at: datetime


class SessionCartSnapshotListResponse(BaseModel):
    items: list[SessionCartSnapshotResponse]
    total: int
    limit: int
    offset: int


class RequestUnlockRequest(BaseModel):
    cabinet_code: str = Field(min_length=1, max_length=50)


class RequestUnlockResponse(BaseModel):
    session_id: UUID
    session_code: str
    cabinet_code: str
    status: ShoppingSessionStatus
    created_at: datetime


class PendingUnlockResponse(BaseModel):
    """Trả về cho Pi khi có session AUTHORIZED đang chờ unlock."""
    session_id: UUID
    session_code: str
    user_id: UUID
    cabinet_id: UUID
    cabinet_code: str


class DeviceCurrentSessionResponse(BaseModel):
    """Active cabinet session returned to a gateway after it restarts."""

    session_id: UUID
    session_code: str
    user_id: UUID
    cabinet_id: UUID
    cabinet_code: str
    status: ShoppingSessionStatus
