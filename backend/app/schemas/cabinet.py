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


class DeviceInventoryItem(BaseModel):
    sku: str
    quantity: int = Field(ge=0)


class DeviceInventoryResponse(BaseModel):
    cabinet_id: UUID
    items: list[DeviceInventoryItem]
