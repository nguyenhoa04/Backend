from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


def cart_timestamp_utc(value: datetime) -> datetime:
    """SQLite drops UTC tzinfo; never interpret a stored naive cart time as local."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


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
    cart_version: int | None = Field(default=None, ge=0, description="Monotonic UI projection revision.")
    total_quantity: int
    subtotal: int
    updated_at: datetime
    items: list[TempCartTelemetryItem]

    @field_validator("updated_at")
    @classmethod
    def normalize_updated_at(cls, value: datetime) -> datetime:
        # Shared boundary covers persisted carts, cache/telemetry fallback,
        # REST, initial WebSocket snapshots and realtime broadcasts.
        return cart_timestamp_utc(value)
