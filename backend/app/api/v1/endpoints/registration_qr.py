from fastapi import APIRouter

from app.api.deps import DBSessionDep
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
    registration_qr_token = RegistrationQrService(db).validate_registration_qr(payload)
    return RegistrationQrValidateResponse(
        valid=True,
        can_register=True,
        message="Registration QR is valid.",
        context=registration_qr_token,
    )
