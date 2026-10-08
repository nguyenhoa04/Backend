from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.order import OrderResponse
from app.schemas.session import ShoppingSessionResponse


class SessionLifecycleResponse(BaseModel):
    session_id: UUID
    status: str
    session_status: str
    order_id: UUID | None = None
    order_code: str | None = None
    final_amount: Decimal
    payment_status: str | None = None
    failure_code: str | None = None
    failure_reason: str | None = None
    updated_at: datetime
    lifecycle_version: int | None = None
    wallet_balance: Decimal | None = None
    cart_version: int | None = None
    trace: dict | None = None
    session: ShoppingSessionResponse
    order: OrderResponse | None = None
