import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.vnd_amount import VndAmount


class DebtStatus(str, enum.Enum):
    OPEN = "OPEN"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    WRITTEN_OFF = "WRITTEN_OFF"


class Debt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "debts"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_debts_order_id"),
        CheckConstraint("original_amount > 0", name="ck_debts_original_positive"),
        CheckConstraint("remaining_amount >= 0 AND remaining_amount <= original_amount", name="ck_debts_remaining_bounds"),
        CheckConstraint("original_amount = CAST(original_amount AS BIGINT) AND remaining_amount = CAST(remaining_amount AS BIGINT)", name="ck_debts_whole_vnd"),
        CheckConstraint("currency = 'VND'", name="ck_debts_currency_vnd"),
        CheckConstraint("status != 'OPEN' OR remaining_amount = original_amount", name="ck_debts_open_amount"),
        CheckConstraint("status != 'PARTIALLY_PAID' OR (remaining_amount > 0 AND remaining_amount < original_amount)", name="ck_debts_partial_amount"),
        CheckConstraint("status != 'PAID' OR remaining_amount = 0", name="ck_debts_paid_amount"),
        CheckConstraint("status != 'WRITTEN_OFF' OR written_off_at IS NOT NULL", name="ck_debts_write_off_audit"),
        Index("ix_debts_user_status", "user_id", "status"),
        Index("ix_debts_status_due_at", "status", "due_at"),
        Index("ix_debts_status_write_off_at", "status", "write_off_at"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False)
    # Nullable for legacy orders without a session; ownership is checked by the
    # future creation service, not inferred from these existence-only FKs.
    session_id: Mapped[UUID | None] = mapped_column(ForeignKey("shopping_sessions.id", ondelete="RESTRICT"), index=True)
    original_amount: Mapped[int] = mapped_column(VndAmount(), nullable=False)
    remaining_amount: Mapped[int] = mapped_column(VndAmount(), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="VND", server_default="VND", nullable=False)
    status: Mapped[DebtStatus] = mapped_column(
        Enum(DebtStatus, native_enum=False, create_constraint=True, name="debt_status",
             values_callable=lambda cls: [value.value for value in cls]),
        default=DebtStatus.OPEN, server_default=DebtStatus.OPEN.value, nullable=False,
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    write_off_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    written_off_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
