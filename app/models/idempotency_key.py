import enum
from typing import Any

from sqlalchemy import Enum, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class IdempotencyKeyStatus(str, enum.Enum):
    PROCESSING = "processing"
    COMPLETED = "completed"


class IdempotencyKey(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    request_method: Mapped[str] = mapped_column(String(10), nullable=False)
    request_path: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[IdempotencyKeyStatus] = mapped_column(
        Enum(
            IdempotencyKeyStatus,
            name="idempotency_key_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=IdempotencyKeyStatus.PROCESSING,
        server_default=IdempotencyKeyStatus.PROCESSING.value,
        nullable=False,
    )
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
