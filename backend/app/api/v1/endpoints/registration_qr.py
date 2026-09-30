from fastapi import APIRouter, HTTPException, status

from app.api.deps import DBSessionDep
from app.core.exceptions import ConflictError, NotFoundError, TokenExpiredError, TokenRevokedError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.registration_qr import RegistrationQrValidateRequest, RegistrationQrValidateResponse
from app.services.registration_qr_service import RegistrationQrService


router = APIRouter()


@router.post(
    "/validate",
    response_model=RegistrationQrValidateResponse,
    summary="Validate registration QR token",
    description="Validate a registration QR token and return trusted registration context for the mobile app before user registration.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def validate_registration_qr(
    payload: RegistrationQrValidateRequest,
    db: DBSessionDep,
) -> RegistrationQrValidateResponse:
    service = RegistrationQrService(db)
    try:
        registration_qr_token = service.validate_registration_qr(payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (TokenExpiredError, TokenRevokedError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return RegistrationQrValidateResponse(
        valid=True,
        can_register=True,
        message="Registration QR is valid.",
        context=registration_qr_token,
    )

