from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.qr_access_token import QrAccessTokenStatus
from app.schemas.common import ORMBaseSchema


class QrAccessTokenCreate(BaseModel):
    user_id: UUID | None = None
    cabinet_code: str = Field(min_length=1, max_length=50)


class QrAccessTokenValidateRequest(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    cabinet_code: str = Field(min_length=1, max_length=50)


class QrAccessTokenResponse(ORMBaseSchema):
    id: UUID
    token: str
    user_id: UUID
    cabinet_id: UUID
    cabinet_code: str
    status: QrAccessTokenStatus
    expires_at: datetime
    used_at: datetime | None
    created_at: datetime
    updated_at: datetime


class QrAccessTokenValidateResponse(BaseModel):
    valid: bool
    message: str
    token_data: QrAccessTokenResponse | None = None
