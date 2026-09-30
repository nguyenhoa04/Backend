import hashlib
import json
from typing import Any

from fastapi import HTTPException, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
from app.repositories.idempotency_key_repository import IdempotencyKeyRepository


class IdempotencyService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = IdempotencyKeyRepository(db)

    def begin(self, *, key: str | None, method: str, path: str, body: Any) -> IdempotencyKey:
        if not key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing Idempotency-Key header.",
            )
        if len(key) > 128:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Idempotency-Key must be at most 128 characters.",
            )

        request_hash = self.hash_request_body(body)
        existing = self.repository.get_by_key(key)
        if existing:
            if (
                existing.request_method != method
                or existing.request_path != path
                or existing.request_hash != request_hash
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency-Key was already used with a different request.",
                )
            if existing.status == IdempotencyKeyStatus.COMPLETED and existing.response_body is not None:
                return existing
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Request with this Idempotency-Key is already being processed.",
            )

        record = IdempotencyKey(
            key=key,
            request_method=method,
            request_path=path,
            request_hash=request_hash,
        )
        try:
            self.repository.create(record)
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            return self.begin(key=key, method=method, path=path, body=body)
        return record

    def complete(self, record: IdempotencyKey, *, response_body: Any, status_code: int) -> dict[str, Any] | list[Any]:
        encoded_body = jsonable_encoder(response_body)
        record.status = IdempotencyKeyStatus.COMPLETED
        record.response_status_code = status_code
        record.response_body = encoded_body
        self.repository.update(record)
        self.db.commit()
        return encoded_body

    @staticmethod
    def hash_request_body(body: Any) -> str:
        encoded_body = jsonable_encoder(body)
        serialized = json.dumps(encoded_body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
