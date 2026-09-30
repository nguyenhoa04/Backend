from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.user import UserCreateRequest, UserResponse


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=256)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=256)


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserResponse


class CurrentUserResponse(BaseModel):
    user: UserResponse


RegisterRequest = UserCreateRequest
