import enum
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import Enum, ForeignKey, JSON, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WalletTransactionType(str, enum.Enum):
    TOPUP = "topup"
    DEBT_REPAYMENT = "debt_repayment"
    DEBIT = "debit"
    PURCHASE = "purchase"
    REFUND = "refund"
    ADJUSTMENT = "adjustment"


class WalletTransactionDirection(str, enum.Enum):
    CREDIT = "credit"
    DEBIT = "debit"


class WalletTransactionStatus(str, enum.Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class WalletTransaction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "wallet_transactions"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "transaction_type",
            name="uq_wallet_transactions_order_type",
        ),
    )

    wallet_id = mapped_column(ForeignKey("wallets.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True)
    order_id = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), index=True, nullable=True)
    session_id = mapped_column(ForeignKey("shopping_sessions.id", ondelete="SET NULL"), index=True, nullable=True)
    transaction_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, index=True, nullable=True)
    transaction_type: Mapped[WalletTransactionType] = mapped_column(
        Enum(
            WalletTransactionType,
            name="wallet_transaction_type",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    direction: Mapped[WalletTransactionDirection | None] = mapped_column(
        Enum(
            WalletTransactionDirection,
            name="wallet_transaction_direction",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=True,
    )
    status: Mapped[WalletTransactionStatus] = mapped_column(
        Enum(
            WalletTransactionStatus,
            name="wallet_transaction_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=WalletTransactionStatus.PENDING,
        server_default=WalletTransactionStatus.PENDING.value,
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_before: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reference_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    reference_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    wallet = relationship("Wallet", back_populates="transactions")
    order = relationship("Order", back_populates="wallet_transactions")
