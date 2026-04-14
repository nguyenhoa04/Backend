from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.order import OrderResponse
from app.schemas.wallet import WalletTransactionResponse


class PaymentRequest(BaseModel):
    description: str | None = Field(default=None, max_length=255)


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
