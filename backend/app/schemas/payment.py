from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.order import OrderResponse
from app.schemas.wallet import WalletTransactionResponse
from app.models.payment_attempt import PaymentAttemptStatus
from app.schemas.common import ORMBaseSchema


class PaymentRequest(BaseModel):
    description: str | None = Field(default=None, max_length=255)


class LegacyDebtRepairRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


class PaymentResponse(BaseModel):
    message: str
    order: OrderResponse
    transaction: WalletTransactionResponse
    wallet_balance_after: Decimal


class RefundRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class RefundResponse(BaseModel):
    message: str
    order: OrderResponse
    transaction: WalletTransactionResponse
    wallet_balance_after: Decimal


class PaymentAttemptResponse(ORMBaseSchema):
    id: UUID
    order_id: UUID
    user_id: UUID
    wallet_id: UUID | None
    wallet_transaction_id: UUID | None
    idempotency_key: str | None
    status: PaymentAttemptStatus
    amount: Decimal
    currency: str
    failure_code: str | None
    failure_message: str | None
    created_at: datetime
    updated_at: datetime


class PaymentAttemptListResponse(BaseModel):
    items: list[PaymentAttemptResponse]
    total: int
