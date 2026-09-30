from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class TempCartTelemetryItem(BaseModel):
    product_id: UUID | None = None
    sku: str = Field(min_length=1, max_length=100)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    quantity: int = Field(ge=0)
    unit_price: int | None = Field(default=None, ge=0)
    unit_weight_grams: float | None = Field(default=None, ge=0)


class TempCartTelemetryRequest(BaseModel):
    session_id: UUID
    snapshot_version: str = Field(min_length=1, max_length=255)
    items: list[TempCartTelemetryItem]
    total_quantity: int = Field(ge=0)


class TempCartTelemetryResponse(BaseModel):
    session_id: UUID
    snapshot_version: str
    total_quantity: int
    subtotal: int
    updated_at: datetime
    items: list[TempCartTelemetryItem]
