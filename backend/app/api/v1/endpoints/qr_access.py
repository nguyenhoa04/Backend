from fastapi import APIRouter, HTTPException, status

from app.api.deps import DBSessionDep
from app.core.exceptions import ConflictError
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
    description=(
        "Generate a short-lived single-use QR access token for a user and cabinet. "
        "Generating again revokes any earlier unused token for the same user and cabinet, "
        "so the newest QR is always the one that works."
    ),
    responses={
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def generate_qr_token(payload: QrAccessTokenCreate, db: DBSessionDep) -> QrAccessTokenResponse:
    return QrAccessService(db).generate_qr_token(payload)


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
    try:
        qr_token = QrAccessService(db).validate_qr_token(payload)
    except ConflictError as exc:
        # Validation is a yes/no check for the gateway, so conflicts are reported as 400, not 409.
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
    return QrAccessService(db).get_token_by_token(token)
