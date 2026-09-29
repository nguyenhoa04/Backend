from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ORMBaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TimestampedSchema(ORMBaseSchema):
    id: UUID
    created_at: datetime
    updated_at: datetime


class ErrorResponse(BaseModel):
    detail: str
    error_code: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class ErrorEnvelopeDetail(BaseModel):
    code: str
    message: str
    details: Optional[Any] = None


class ErrorEnvelopeResponse(BaseModel):
    success: bool = False
    detail: str
    error: ErrorEnvelopeDetail


class MessageResponse(BaseModel):
    message: str
