from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.order import OrderPaymentStatus, OrderStatus
from app.schemas.common import ORMBaseSchema


class OrderItemInput(BaseModel):
    product_id: UUID | None = None
    sku_snapshot: str = Field(min_length=1, max_length=100)
    product_name_snapshot: str = Field(min_length=1, max_length=255)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    quantity: int = Field(gt=0)


class OrderCreateFromCartRequest(BaseModel):
    session_id: UUID
    items: list[OrderItemInput] = Field(min_length=1)
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=500)


class OrderItemResponse(ORMBaseSchema):
    id: UUID
    product_id: UUID | None
    sku_snapshot: str
    product_name_snapshot: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal
    created_at: datetime
    updated_at: datetime


class OrderResponse(ORMBaseSchema):
    id: UUID
    order_code: str
    session_id: UUID | None
    user_id: UUID
    wallet_id: UUID | None
    status: OrderStatus
    payment_status: OrderPaymentStatus
    subtotal_amount: Decimal
    discount_amount: Decimal
    final_amount: Decimal
    refunded_amount: Decimal
    currency: str
    note: Optional[str]
    items: list[OrderItemResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    limit: int
    offset: int
