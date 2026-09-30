from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.registration_qr_token import RegistrationQrTokenStatus
from app.schemas.common import ORMBaseSchema


class RegistrationQrValidateRequest(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    cabinet_code: str | None = Field(default=None, min_length=1, max_length=50)


class RegistrationQrContextResponse(ORMBaseSchema):
    id: UUID
    token: str
    cabinet_id: UUID
    cabinet_code: str | None
    cabinet_name: str | None
    status: RegistrationQrTokenStatus
    expires_at: datetime | None
    max_uses: int | None
    used_count: int


class RegistrationQrValidateResponse(BaseModel):
    valid: bool
    can_register: bool
    message: str
    context: RegistrationQrContextResponse | None = None

