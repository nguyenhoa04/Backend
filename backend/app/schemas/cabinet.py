from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.cabinet import CabinetStatus
from app.schemas.common import ORMBaseSchema


class CabinetResponse(ORMBaseSchema):
    id: UUID
    cabinet_code: str
    name: str
    device_code: str | None
    status: CabinetStatus
    created_at: datetime
    updated_at: datetime


class CabinetCreateRequest(BaseModel):
    cabinet_code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=255)
    device_code: str | None = Field(default=None, min_length=1, max_length=100)
    status: CabinetStatus = CabinetStatus.ACTIVE


class CabinetListResponse(BaseModel):
    items: list[CabinetResponse]
    total: int
    limit: int
    offset: int


class CabinetDeviceCredentialsResponse(BaseModel):
    cabinet_id: UUID
    cabinet_code: str
    device_code: str
    device_api_key: str


class DeviceWeightCalibration(BaseModel):
    unit_weight_grams: float
    weight_tolerance_grams: float
    weight_mean_grams: float | None = None
    weight_std_dev_grams: float | None = None
    weight_min_grams: float | None = None
    weight_max_grams: float | None = None
    weight_sample_count: int = 0


class DeviceInventoryItem(BaseModel):
    sku: str
    quantity: int = Field(ge=0)
    weight_calibration: DeviceWeightCalibration | None = None


class DeviceInventoryResponse(BaseModel):
    cabinet_id: UUID
    items: list[DeviceInventoryItem]
