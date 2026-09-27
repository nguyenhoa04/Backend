from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner_or_staff
from app.api.idempotency import begin_idempotent_request, complete_idempotent_request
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
def generate_qr_token(
    payload: QrAccessTokenCreate,
    db: DBSessionDep,
    current_user: CurrentUserDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> QrAccessTokenResponse:
    if payload.user_id is not None:
        if current_user.id != payload.user_id and current_user.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only generate QR tokens for yourself.",
            )
    service = QrAccessService(db)
    idempotency_record = begin_idempotent_request(
        db,
        key=idempotency_key,
        method=request.method,
        path=request.url.path,
        body=payload,
    )
    if isinstance(idempotency_record, JSONResponse):
        return idempotency_record
    try:
        qr_token = service.generate_qr_token(payload, user_id=payload.user_id or current_user.id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return complete_idempotent_request(
        db,
        idempotency_record,
        response_body=QrAccessTokenResponse.model_validate(qr_token),
        status_code=status.HTTP_201_CREATED,
    )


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
def validate_qr_token(
    payload: QrAccessTokenValidateRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> QrAccessTokenValidateResponse:
    service = QrAccessService(db)
    try:
        qr_token = service.get_token_by_token(payload.token)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    ensure_owner_or_staff(
        owner_id=qr_token.user_id,
        current_user=current_user,
        resource_name="QR tokens",
    )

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
def get_qr_token(
    token: str,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> QrAccessTokenResponse:
    service = QrAccessService(db)
    try:
        qr_token = service.get_token_by_token(token)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    ensure_owner_or_staff(
        owner_id=qr_token.user_id,
        current_user=current_user,
        resource_name="QR tokens",
    )
    return qr_token
