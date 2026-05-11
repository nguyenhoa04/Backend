from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUserDep, DBSessionDep
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    TokenAlreadyUsedError,
    TokenExpiredError,
    TokenRevokedError,
)
from app.models.user import UserRole
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.qr_access import (
    QrAccessTokenCreate,
    QrAccessTokenResponse,
    QrAccessTokenValidateRequest,
    QrAccessTokenValidateResponse,
)
from app.services.qr_access_service import QrAccessService


router = APIRouter()


@router.post(
    "/generate",
    response_model=QrAccessTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate QR access token",
    description="Generate a short-lived single-use QR access token for a user and cabinet.",
    responses={
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def generate_qr_token(payload: QrAccessTokenCreate, db: DBSessionDep, current_user: CurrentUserDep) -> QrAccessTokenResponse:
    if current_user.id != payload.user_id and current_user.role not in {UserRole.ADMIN, UserRole.OPERATOR}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only generate QR tokens for yourself.")
    service = QrAccessService(db)
    try:
        return service.generate_qr_token(payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post(
    "/validate",
    response_model=QrAccessTokenValidateResponse,
    summary="Validate QR access token",
    description="Validate a QR token for a cabinet without creating a shopping session. Useful for diagnostics and gateway checks.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def validate_qr_token(payload: QrAccessTokenValidateRequest, db: DBSessionDep) -> QrAccessTokenValidateResponse:
    service = QrAccessService(db)
    try:
        qr_token = service.validate_qr_token(payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (TokenExpiredError, TokenAlreadyUsedError, TokenRevokedError, ConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return QrAccessTokenValidateResponse(
        valid=True,
        message="QR token is valid.",
        token_data=qr_token,
    )


@router.get(
    "/{token}",
    response_model=QrAccessTokenResponse,
    summary="Get QR token by value",
    description="Debug endpoint for retrieving the current state of a QR token.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_qr_token(token: str, db: DBSessionDep) -> QrAccessTokenResponse:
    service = QrAccessService(db)
    try:
        return service.get_token_by_token(token)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
