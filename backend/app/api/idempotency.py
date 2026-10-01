from typing import Any

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
from app.services.idempotency_service import IdempotencyService
from app.repositories.idempotency_key_repository import IdempotencyKeyRepository


def begin_idempotent_request(
    db: Session,
    *,
    key: str | None,
    method: str,
    path: str,
    body: Any,
) -> IdempotencyKey | JSONResponse:
    record = IdempotencyService(db).begin(key=key, method=method, path=path, body=body)
    if record.status == IdempotencyKeyStatus.COMPLETED:
        return JSONResponse(
            status_code=record.response_status_code or 200,
            content=record.response_body,
        )
    return record


def recoverable_idempotency_record(db: Session, *, key: str | None, method: str, path: str, body: Any):
    """Only recover a matching request with separately proven durable effects.

    Callers must find the committed order/payment before reusing this record;
    otherwise the ordinary in-flight request conflict remains in force.
    """
    record = IdempotencyKeyRepository(db).get_by_key(key) if key else None
    if (record and record.status == IdempotencyKeyStatus.PROCESSING
            and record.request_method == method and record.request_path == path
            and record.request_hash == IdempotencyService.hash_request_body(body)):
        return record
    return None


def complete_idempotent_request(
    db: Session,
    record: IdempotencyKey,
    *,
    response_body: Any,
    status_code: int,
) -> JSONResponse:
    body = IdempotencyService(db).complete(
        record,
        response_body=response_body,
        status_code=status_code,
    )
    return JSONResponse(status_code=status_code, content=body)


def complete_idempotent_error(
    db: Session,
    record: IdempotencyKey,
    *,
    detail: str,
    status_code: int,
) -> JSONResponse:
    return complete_idempotent_request(
        db,
        record,
        response_body={"detail": detail},
        status_code=status_code,
    )
