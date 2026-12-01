"""payOS payment links

Revision ID: 20261201_0023
Revises: 20261029_0022
Create Date: 2026-11-30 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ENUM


revision: str = "20261201_0023"
down_revision: Union[str, Sequence[str], None] = "20261029_0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


payos_payment_status = ENUM(
    "PENDING",
    "PROCESSING",
    "UNDERPAID",
    "PAID",
    "CANCELLED",
    "EXPIRED",
    "FAILED",
    "AMOUNT_MISMATCH",
    name="payos_payment_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    payos_payment_status.create(bind, checkfirst=True)

    op.create_table(
        "payos_payments",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("payos_order_code", sa.BigInteger(), nullable=False),
        sa.Column("payment_link_id", sa.String(length=64), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("paid_amount", sa.Integer(), nullable=True),
        sa.Column("description", sa.String(length=25), nullable=False),
        sa.Column("status", payos_payment_status, nullable=False, server_default="PENDING"),
        sa.Column("checkout_url", sa.Text(), nullable=False),
        sa.Column("qr_code", sa.Text(), nullable=False),
        sa.Column("bank_bin", sa.String(length=20), nullable=True),
        sa.Column("account_number", sa.String(length=50), nullable=True),
        sa.Column("account_name", sa.String(length=255), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="VND"),
        sa.Column("reference", sa.String(length=128), nullable=True),
        sa.Column("transaction_date_time", sa.String(length=40), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("fulfilled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.CheckConstraint("amount > 0 AND amount <= 2147483647", name="ck_payos_positive_amount"),
        sa.CheckConstraint("paid_amount IS NULL OR paid_amount >= 0", name="ck_payos_paid_amount"),
        sa.CheckConstraint("NOT fulfilled OR (status = 'PAID' AND paid_amount IS NOT NULL "
            "AND paid_amount = amount AND paid_at IS NOT NULL AND failure_reason IS NULL)",
            name="ck_payos_fulfilled_evidence"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_payos_payments_order_id"), "payos_payments", ["order_id"], unique=False)
    op.create_index(op.f("ix_payos_payments_payos_order_code"), "payos_payments", ["payos_order_code"], unique=True)
    op.create_index(op.f("ix_payos_payments_payment_link_id"), "payos_payments", ["payment_link_id"], unique=True)
    op.create_index("uq_payos_unresolved_order", "payos_payments", ["order_id"], unique=True,
        sqlite_where=sa.text("status NOT IN ('CANCELLED', 'EXPIRED')"),
        postgresql_where=sa.text("status NOT IN ('CANCELLED', 'EXPIRED')"))


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("payOS downgrade requires online validation of payment history.")
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM payos_payments")):
        raise RuntimeError("payOS downgrade refused: payment history must be preserved.")
    op.drop_index("uq_payos_unresolved_order", table_name="payos_payments")
    op.drop_index(op.f("ix_payos_payments_payment_link_id"), table_name="payos_payments")
    op.drop_index(op.f("ix_payos_payments_payos_order_code"), table_name="payos_payments")
    op.drop_index(op.f("ix_payos_payments_order_id"), table_name="payos_payments")
    op.drop_table("payos_payments")
    payos_payment_status.drop(op.get_bind(), checkfirst=True)
