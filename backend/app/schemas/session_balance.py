from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class SessionBalanceResponse(BaseModel):
    session_id: UUID
    cart_version: int
    wallet_version: int
    wallet_balance: Decimal | None
    cart_total: Decimal
    shortfall_amount: Decimal
    insufficient_balance: bool
