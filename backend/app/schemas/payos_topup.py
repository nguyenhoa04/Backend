from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.models.payos_topup import PayosTopupStatus
from app.schemas.common import ORMBaseSchema


class PayosTopupCreateRequest(BaseModel):
    amount: int = Field(strict=True, ge=2000, le=2147483647)
    description: str | None = Field(default=None, max_length=100)


class PayosTopupResponse(ORMBaseSchema):
    id: UUID
    user_id: UUID
    wallet_id: UUID
    idempotency_key: str
    payos_order_code: int
    amount: int
    note: str | None
    description: str
    status: PayosTopupStatus
    is_sandbox: bool
    payment_link_id: str | None
    checkout_url: str | None
    qr_code: str | None
    account_number: str | None
    account_name: str | None
    bank_bin: str | None
    paid_amount: int | None
    expired_at: datetime
    credited: bool
    credited_at: datetime | None
    wallet_transaction_id: UUID | None
    wallet_balance_after: int | None
    debt_applied: int | None
    failure_reason: str | None
    cancellation_reason: str | None

    @field_validator("expired_at", "credited_at")
    @classmethod
    def utc_timestamps(cls, value):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class PendingPayosTopupResponse(BaseModel):
    topup: PayosTopupResponse | None
