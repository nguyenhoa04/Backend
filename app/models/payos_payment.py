import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, Integer, JSON, String, Text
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
        nullable=False,
    )
    checkout_url: Mapped[str] = mapped_column(Text, nullable=False)
    qr_code: Mapped[str] = mapped_column(Text, nullable=False)
    bank_bin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    account_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    account_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="VND", nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    transaction_date_time: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    expired_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fulfilled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    order = relationship("Order", back_populates="payos_payments")
