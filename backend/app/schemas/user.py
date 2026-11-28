from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.models.user import UserRole, UserStatus
from app.schemas.common import ORMBaseSchema
from app.schemas.account_consent import RegistrationConsents
from app.schemas.academic_demo import DemoAcknowledgements


class UserCreateRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=255)
    phone_number: Optional[str] = Field(default=None, max_length=20)
    password: str = Field(min_length=8, max_length=128)
    account_consents: RegistrationConsents | None = None
    demo_acknowledgements: DemoAcknowledgements | None = None
    terms_version: Optional[str] = Field(default=None, min_length=1, max_length=64)
    displayed_content_hash: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class UserLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserResponse(ORMBaseSchema):
    id: UUID
    email: EmailStr
    full_name: str
    phone_number: Optional[str]
    role: UserRole
    status: UserStatus
    created_at: datetime
    updated_at: datetime


class UserListResponse(BaseModel):
    items: list[UserResponse]
    total: int
    limit: int
    offset: int
