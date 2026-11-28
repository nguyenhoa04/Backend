from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SessionReset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable command, audit record and permanent tombstone, even after demo deletion."""

    __tablename__ = "session_resets"
    # Intentionally no cascading foreign keys: reset evidence must outlive the
    # session (and an optional local-demo hard delete).
    session_id: Mapped[UUID] = mapped_column(Uuid, unique=True, nullable=False)
    cabinet_id: Mapped[UUID] = mapped_column(Uuid, index=True, nullable=False)
    admin_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_code: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="RESET_PENDING", nullable=False)
    gateway_error: Mapped[str | None] = mapped_column(String(255))
    gateway_receipt: Mapped[dict | None] = mapped_column(JSON)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hard_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by_admin_id: Mapped[UUID | None] = mapped_column(Uuid)
