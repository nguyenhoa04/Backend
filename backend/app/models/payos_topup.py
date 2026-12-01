"""Durable payOS funding requests, independent of cabinet purchase orders."""
import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PayosTopupStatus(str, enum.Enum):
    CREATING = "CREATING"
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    UNDERPAID = "UNDERPAID"
    PAID = "PAID"
    CREDITED = "CREDITED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"


UNRESOLVED_TOPUP_STATUSES = tuple(s for s in PayosTopupStatus if s not in {
    PayosTopupStatus.CREDITED, PayosTopupStatus.CANCELLED, PayosTopupStatus.EXPIRED})
OPEN_TOPUP_STATUSES = (PayosTopupStatus.CREATING, PayosTopupStatus.PENDING,
                      PayosTopupStatus.PROCESSING, PayosTopupStatus.UNDERPAID)


class PayosTopup(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "payos_topups"

    user_id = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    wallet_id = mapped_column(ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payos_order_code: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    note: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(9), nullable=False)
    status: Mapped[PayosTopupStatus] = mapped_column(Enum(PayosTopupStatus,
        name="payos_topup_status", native_enum=False, create_constraint=True, length=24,
        values_callable=lambda kind: [s.value for s in kind]),
        nullable=False, default=PayosTopupStatus.CREATING, server_default="CREATING")
    is_sandbox: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    payment_link_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    checkout_url: Mapped[str | None] = mapped_column(Text)
    qr_code: Mapped[str | None] = mapped_column(Text)
    account_number: Mapped[str | None] = mapped_column(String(50))
    account_name: Mapped[str | None] = mapped_column(String(255))
    bank_bin: Mapped[str | None] = mapped_column(String(20))
    paid_amount: Mapped[int | None] = mapped_column(BigInteger)
    reference: Mapped[str | None] = mapped_column(String(128))
    transaction_date_time: Mapped[str | None] = mapped_column(String(40))
    expired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wallet_transaction_id = mapped_column(ForeignKey("wallet_transactions.id", ondelete="RESTRICT"), unique=True)
    wallet_balance_after: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    debt_applied: Mapped[int | None] = mapped_column(BigInteger)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    cancellation_reason: Mapped[str | None] = mapped_column(String(255))

    wallet = relationship("Wallet")
    transaction = relationship("WalletTransaction")

    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_payos_topup_user_key"),
        CheckConstraint("amount >= 2000 AND amount <= 2147483647", name="ck_payos_topup_amount"),
        CheckConstraint("payos_order_code >= 2147483648 AND payos_order_code <= 4294967295", name="ck_payos_topup_code"),
        CheckConstraint("paid_amount IS NULL OR paid_amount >= 0", name="ck_payos_topup_paid_amount"),
        CheckConstraint("status != 'CREDITED' OR (wallet_transaction_id IS NOT NULL AND credited_at IS NOT NULL "
            "AND paid_amount IS NOT NULL AND paid_amount = amount AND paid_at IS NOT NULL "
            "AND wallet_balance_after IS NOT NULL AND debt_applied IS NOT NULL AND failure_reason IS NULL)",
            name="ck_payos_topup_credit_evidence"),
        Index("uq_payos_topup_open_wallet", wallet_id, unique=True,
            sqlite_where=status.in_(OPEN_TOPUP_STATUSES),
            postgresql_where=status.in_(OPEN_TOPUP_STATUSES)),
    )

    @property
    def credited(self):
        return self.status == PayosTopupStatus.CREDITED and self.wallet_transaction_id is not None
