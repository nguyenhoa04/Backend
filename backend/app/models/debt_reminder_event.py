from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class DebtReminderEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Reserve one logical reminder occurrence/channel before future delivery."""

    __tablename__ = "debt_reminder_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_debt_reminder_events_idempotency_key"),
        UniqueConstraint("debt_id", "reminder_key", "channel", name="uq_debt_reminder_events_occurrence"),
        CheckConstraint("length(trim(reminder_key)) > 0 AND length(trim(channel)) > 0 AND length(trim(idempotency_key)) > 0", name="ck_debt_reminder_events_keys_nonempty"),
        Index("ix_debt_reminder_events_pending", "sent_at", "scheduled_for"),
    )

    debt_id: Mapped[UUID] = mapped_column(ForeignKey("debts.id", ondelete="RESTRICT"), index=True, nullable=False)
    reminder_key: Mapped[str] = mapped_column(String(128), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
