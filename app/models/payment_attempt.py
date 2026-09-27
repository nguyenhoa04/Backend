import enum
from decimal import Decimal

from sqlalchemy import Enum, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PaymentAttemptStatus(str, enum.Enum):
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class PaymentAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "payment_attempts"

    order_id = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    wallet_id = mapped_column(ForeignKey("wallets.id", ondelete="SET NULL"), index=True, nullable=True)
    wallet_transaction_id = mapped_column(
        ForeignKey("wallet_transactions.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, index=True, nullable=True)
    status: Mapped[PaymentAttemptStatus] = mapped_column(
        Enum(
            PaymentAttemptStatus,
            name="payment_attempt_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=PaymentAttemptStatus.PROCESSING,
        server_default=PaymentAttemptStatus.PROCESSING.value,
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    failure_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    order = relationship("Order", back_populates="payment_attempts")
    wallet = relationship("Wallet")
    wallet_transaction = relationship("WalletTransaction")
