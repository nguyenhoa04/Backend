from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.core.exceptions import UnlockValidationError


def _build_error_payload(
    *,
    status_code: int,
    message: str,
    code: str,
    details=None,
) -> dict:
    return {
        "success": False,
        "detail": message,
        "error": {
            "code": code,
            "message": message,
            "details": details,
        },
    }


async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, str):
        message = exc.detail
        details = None
    else:
        message = "Request failed."
        details = exc.detail

    return JSONResponse(
        status_code=exc.status_code,
        content=_build_error_payload(
            status_code=exc.status_code,
            message=message,
            code=f"http_{exc.status_code}",
            details=details,
        ),
    )


async def request_validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=jsonable_encoder(
            _build_error_payload(
                status_code=422,
                message="Request validation failed.",
                code="validation_error",
                details=exc.errors(),
            )
        ),
    )


async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_build_error_payload(
            status_code=500,
            message="Internal server error.",
            code="internal_server_error",
            details={"exception_type": exc.__class__.__name__},
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    from app.services.terms_document_service import TermsConsentError

    async def terms_error_handler(_: Request, exc: TermsConsentError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_build_error_payload(
            status_code=exc.status_code, message=str(exc), code=exc.code))

    app.add_exception_handler(TermsConsentError, terms_error_handler)
    async def unlock_error_handler(_: Request, exc: UnlockValidationError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=jsonable_encoder(
            _build_error_payload(status_code=exc.status_code, message=str(exc),
                                 code=exc.code, details=exc.details)))

    app.add_exception_handler(UnlockValidationError, unlock_error_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
