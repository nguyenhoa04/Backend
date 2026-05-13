from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import ORMBaseSchema


class WeightTelemetryRequest(BaseModel):
    session_id: UUID | None = None
    device_timestamp: datetime | None = None
    current_weight_g: float | None = None
    stable_weight_g: float | None = None
    baseline_weight_g: float | None = None
    is_weight_stable: bool = False


class HardwareStatusTelemetryRequest(WeightTelemetryRequest):
    is_online: bool = False
    door_state: str | None = Field(default=None, max_length=50)
    lock_state: str | None = Field(default=None, max_length=50)
    relay_state: str | None = Field(default=None, max_length=50)
    sync_state: str | None = Field(default=None, max_length=50)
    sync_message: str | None = Field(default=None, max_length=255)


class EstimatedWeightPriceResponse(BaseModel):
    sku: str
    name: str
    unit_price: int
    quantity: int
    matched_weight_g: float
    residual_g: float


class LatestCabinetTelemetryResponse(BaseModel):
    cabinet_id: UUID
    session_id: UUID | None = None
    device_timestamp: datetime
    updated_at: datetime
    is_online: bool = False
    door_state: str | None = None
    lock_state: str | None = None
    relay_state: str | None = None
    current_weight_g: float | None = None
    stable_weight_g: float | None = None
    baseline_weight_g: float | None = None
    is_weight_stable: bool = False
    estimated_item: EstimatedWeightPriceResponse | None = None


class DeviceTelemetryRawResponse(ORMBaseSchema):
    id: UUID
    cabinet_id: UUID
    session_id: UUID | None = None
    sensor_type: str
    shelf_id: str | None = None
    raw_value: Decimal | None = None
    normalized_value: Decimal | None = None
    payload_json: dict | None = None
    occurred_at_device: datetime | None = None
    received_at_backend: datetime
    created_at: datetime


class DeviceTelemetryRawListResponse(BaseModel):
    items: list[DeviceTelemetryRawResponse]
    total: int
    limit: int
    offset: int
