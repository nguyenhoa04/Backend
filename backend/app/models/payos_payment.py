import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Index, Integer, JSON, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PayosPaymentStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    UNDERPAID = "UNDERPAID"
    PAID = "PAID"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"


class PayosPayment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "payos_payments"

    order_id = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=False)
    payos_order_code: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    payment_link_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True, index=True, nullable=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    paid_amount: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(String(25), nullable=False)
    status: Mapped[PayosPaymentStatus] = mapped_column(
        Enum(
            PayosPaymentStatus,
            name="payos_payment_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=PayosPaymentStatus.PENDING,
        server_default=PayosPaymentStatus.PENDING.value,
        nullable=False,
    )
    checkout_url: Mapped[str] = mapped_column(Text, nullable=False)
    qr_code: Mapped[str] = mapped_column(Text, nullable=False)
    bank_bin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    account_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    account_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="VND", server_default="VND", nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    transaction_date_time: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    expired_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fulfilled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0 AND amount <= 2147483647", name="ck_payos_positive_amount"),
        CheckConstraint("paid_amount IS NULL OR paid_amount >= 0", name="ck_payos_paid_amount"),
        CheckConstraint("NOT fulfilled OR (status = 'PAID' AND paid_amount IS NOT NULL "
            "AND paid_amount = amount AND paid_at IS NOT NULL AND failure_reason IS NULL)",
            name="ck_payos_fulfilled_evidence"),
        Index("uq_payos_unresolved_order", order_id, unique=True,
            sqlite_where=status.not_in((PayosPaymentStatus.CANCELLED, PayosPaymentStatus.EXPIRED)),
            postgresql_where=status.not_in((PayosPaymentStatus.CANCELLED, PayosPaymentStatus.EXPIRED))),
    )

    order = relationship("Order", back_populates="payos_payments")
