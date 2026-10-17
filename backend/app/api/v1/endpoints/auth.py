from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUserDep, DBSessionDep
from app.core.exceptions import ConflictError
from app.schemas.auth import (
    CurrentUserResponse,
    LoginRequest,
    LogoutRequest,
    RefreshTokenRequest,
    RegisterRequest,
    TokenPairResponse,
)
from app.schemas.common import ErrorEnvelopeResponse, MessageResponse
from app.services.auth_service import AuthService


router = APIRouter()


@router.post(
    "/register",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register user",
    description="Create a user account and issue access and refresh tokens.",
    responses={409: {"model": ErrorEnvelopeResponse}, 422: {"model": ErrorEnvelopeResponse}},
)
def register(payload: RegisterRequest, db: DBSessionDep) -> TokenPairResponse:
    service = AuthService(db)
    try:
        user, access_token, refresh_token, expires_at = service.register(payload)
    except ConflictError as exc:
        from app.services.terms_document_service import TermsConsentError
        if isinstance(exc, TermsConsentError):
            db.rollback()
            raise
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        user=user,
    )


@router.post(
    "/login",
    response_model=TokenPairResponse,
    summary="Login user",
    description="Authenticate with email and password and issue access and refresh tokens.",
    responses={401: {"model": ErrorEnvelopeResponse}, 422: {"model": ErrorEnvelopeResponse}},
)
def login(payload: LoginRequest, db: DBSessionDep) -> TokenPairResponse:
    result = AuthService(db).login(payload.email, payload.password)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user, access_token, refresh_token, expires_at = result
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        user=user,
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    summary="Refresh tokens",
    description="Rotate a valid refresh token and issue a new access token and refresh token.",
    responses={401: {"model": ErrorEnvelopeResponse}, 422: {"model": ErrorEnvelopeResponse}},
)
def refresh(payload: RefreshTokenRequest, db: DBSessionDep) -> TokenPairResponse:
    result = AuthService(db).refresh(payload.refresh_token)
    if result is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")
    user, access_token, refresh_token, expires_at = result
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        user=user,
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Logout user",
    description="Revoke a refresh token.",
    responses={422: {"model": ErrorEnvelopeResponse}},
)
def logout(payload: LogoutRequest, db: DBSessionDep) -> MessageResponse:
    AuthService(db).logout(payload.refresh_token)
    return MessageResponse(message="Logged out successfully.")


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    summary="Get current user",
    description="Return the user represented by the bearer access token.",
    responses={401: {"model": ErrorEnvelopeResponse}},
)
def get_me(current_user: CurrentUserDep) -> CurrentUserResponse:
    return CurrentUserResponse(user=current_user)
