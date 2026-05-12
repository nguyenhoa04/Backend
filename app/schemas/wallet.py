from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.wallet_transaction import WalletTransactionDirection, WalletTransactionStatus, WalletTransactionType
from app.schemas.common import ORMBaseSchema


class WalletResponse(ORMBaseSchema):
    id: UUID
    user_id: UUID
    balance: Decimal
    currency: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class WalletCreateRequest(BaseModel):
    currency: str = Field(default="VND", min_length=3, max_length=10)


class WalletTopUpRequest(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    description: Optional[str] = Field(default="Mock top-up", max_length=255)


class WalletTransactionResponse(ORMBaseSchema):
    id: UUID
    wallet_id: UUID
    user_id: Optional[UUID]
    order_id: Optional[UUID]
    session_id: Optional[UUID]
    transaction_code: str
    idempotency_key: Optional[str]
    transaction_type: WalletTransactionType
    direction: Optional[WalletTransactionDirection]
    status: WalletTransactionStatus
    amount: Decimal
    balance_before: Decimal
    balance_after: Decimal
    reference_type: Optional[str]
    reference_id: Optional[UUID]
    description: Optional[str]
    created_at: datetime
    updated_at: datetime


class WalletTopUpResponse(BaseModel):
    wallet: WalletResponse
    transaction: WalletTransactionResponse


class WalletTransactionListResponse(BaseModel):
    items: list[WalletTransactionResponse]
    total: int
    limit: int
    offset: int


class WalletReconciliationMismatch(BaseModel):
    wallet_id: UUID
    user_id: UUID
    wallet_balance: Decimal
    ledger_balance_after: Decimal
    difference: Decimal
    latest_transaction_id: UUID | None


class WalletReconciliationResult(BaseModel):
    checked_wallets: int
    mismatch_count: int
    mismatches: list[WalletReconciliationMismatch]
