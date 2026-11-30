from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.payos_payment import PayosPaymentStatus
from app.schemas.common import ORMBaseSchema
from app.schemas.order import OrderResponse


class PayosPaymentCreateRequest(BaseModel):
    description: str | None = Field(default=None, max_length=25)
    return_url: str | None = Field(default=None, max_length=2048)
    cancel_url: str | None = Field(default=None, max_length=2048)


class PayosCancelRequest(BaseModel):
    cancellation_reason: str | None = Field(default=None, max_length=255)


class PayosConfirmWebhookRequest(BaseModel):
    webhook_url: str = Field(min_length=1, max_length=2048)


class PayosPaymentResponse(ORMBaseSchema):
    id: UUID
    order_id: UUID
    payos_order_code: int
    payment_link_id: str | None
    amount: int
    paid_amount: int | None
    description: str
    status: PayosPaymentStatus
    checkout_url: str
    qr_code: str
    bank_bin: str | None
    account_number: str | None
    account_name: str | None
    currency: str
    reference: str | None
    transaction_date_time: str | None
    expired_at: datetime | None
    paid_at: datetime | None
    cancellation_reason: str | None
    failure_reason: str | None
    fulfilled: bool
    order: OrderResponse
    created_at: datetime
    updated_at: datetime


class PayosPaymentResult(BaseModel):
    message: str
    payment: PayosPaymentResponse


class PayosWebhookAck(BaseModel):
    success: bool = True


class PayosConfirmWebhookResponse(BaseModel):
    webhook_url: str
    account_name: str
    account_number: str
    name: str
    short_name: str
