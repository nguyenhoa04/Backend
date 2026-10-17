from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.vnd_amount import VndAmount


class DebtRepayment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An allocation of an existing wallet ledger movement, not a second ledger."""

    __tablename__ = "debt_repayments"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_debt_repayments_idempotency_key"),
        UniqueConstraint("debt_id", "wallet_transaction_id", name="uq_debt_repayments_debt_transaction"),
        CheckConstraint("amount > 0", name="ck_debt_repayments_amount_positive"),
        CheckConstraint("amount = CAST(amount AS BIGINT)", name="ck_debt_repayments_whole_vnd"),
        CheckConstraint("length(trim(idempotency_key)) > 0", name="ck_debt_repayments_key_nonempty"),
    )

    debt_id: Mapped[UUID] = mapped_column(ForeignKey("debts.id", ondelete="RESTRICT"), index=True, nullable=False)
    wallet_transaction_id: Mapped[UUID] = mapped_column(ForeignKey("wallet_transactions.id", ondelete="RESTRICT"), index=True, nullable=False)
    amount: Mapped[int] = mapped_column(VndAmount(), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    repaid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
