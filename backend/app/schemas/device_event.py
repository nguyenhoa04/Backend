from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.device_event import DeviceEventType
from app.schemas.common import ORMBaseSchema


class DeviceEventCreate(BaseModel):
    cabinet_id: UUID
    session_id: UUID | None = None
    device_type: str = Field(min_length=1, max_length=50)
    device_code: str = Field(min_length=1, max_length=100)
    event_type: DeviceEventType
    correlation_id: str | None = Field(default=None, max_length=100)
    payload_json: dict[str, Any] | None = None


class DeviceEventResponse(ORMBaseSchema):
    id: UUID
    cabinet_id: UUID
    session_id: UUID | None
    device_type: str
    device_code: str
    event_type: DeviceEventType
    correlation_id: str | None
    event_id: str | None = None
    payload_json: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class DeviceEventListResponse(BaseModel):
    items: list[DeviceEventResponse]
    total: int
    limit: int
    offset: int
