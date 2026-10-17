"""Inactive debt, repayment allocation, reminder and terms foundation.

Revision ID: 20261016_0016
Revises: 20261008_0015
No existing financial rows, enums or constraints are changed or backfilled.
"""
from alembic import op
import sqlalchemy as sa


revision = "20261016_0016"
down_revision = "20261008_0015"
branch_labels = depends_on = None


def _timestamps():
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def upgrade():
    op.create_table(
        "debts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("shopping_sessions.id", ondelete="RESTRICT")),
        sa.Column("original_amount", sa.BigInteger(), nullable=False),
        sa.Column("remaining_amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), server_default="VND", nullable=False),
        sa.Column("status", sa.Enum("OPEN", "PARTIALLY_PAID", "PAID", "WRITTEN_OFF",
                  native_enum=False, create_constraint=True, name="debt_status"),
                  server_default="OPEN", nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("write_off_at", sa.DateTime(timezone=True)),
        sa.Column("written_off_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.UniqueConstraint("order_id", name="uq_debts_order_id"),
        sa.CheckConstraint("original_amount > 0", name="ck_debts_original_positive"),
        sa.CheckConstraint("remaining_amount >= 0 AND remaining_amount <= original_amount", name="ck_debts_remaining_bounds"),
        sa.CheckConstraint("original_amount = CAST(original_amount AS BIGINT) AND remaining_amount = CAST(remaining_amount AS BIGINT)", name="ck_debts_whole_vnd"),
        sa.CheckConstraint("currency = 'VND'", name="ck_debts_currency_vnd"),
        sa.CheckConstraint("status != 'OPEN' OR remaining_amount = original_amount", name="ck_debts_open_amount"),
        sa.CheckConstraint("status != 'PARTIALLY_PAID' OR (remaining_amount > 0 AND remaining_amount < original_amount)", name="ck_debts_partial_amount"),
        sa.CheckConstraint("status != 'PAID' OR remaining_amount = 0", name="ck_debts_paid_amount"),
        sa.CheckConstraint("(status = 'WRITTEN_OFF' AND written_off_at IS NOT NULL) OR (status != 'WRITTEN_OFF' AND written_off_at IS NULL)", name="ck_debts_write_off_audit"),
    )
    op.create_index("ix_debts_session_id", "debts", ["session_id"])
    op.create_index("ix_debts_user_status", "debts", ["user_id", "status"])
    op.create_index("ix_debts_status_due_at", "debts", ["status", "due_at"])
    op.create_index("ix_debts_status_write_off_at", "debts", ["status", "write_off_at"])

    op.create_table(
        "debt_repayments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("debt_id", sa.Uuid(), sa.ForeignKey("debts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("wallet_transaction_id", sa.Uuid(), sa.ForeignKey("wallet_transactions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("repaid_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("idempotency_key", name="uq_debt_repayments_idempotency_key"),
        sa.UniqueConstraint("debt_id", "wallet_transaction_id", name="uq_debt_repayments_debt_transaction"),
        sa.CheckConstraint("amount > 0", name="ck_debt_repayments_amount_positive"),
        sa.CheckConstraint("amount = CAST(amount AS BIGINT)", name="ck_debt_repayments_whole_vnd"),
        sa.CheckConstraint("length(trim(idempotency_key)) > 0", name="ck_debt_repayments_key_nonempty"),
    )
    op.create_index("ix_debt_repayments_debt_id", "debt_repayments", ["debt_id"])
    op.create_index("ix_debt_repayments_wallet_transaction_id", "debt_repayments", ["wallet_transaction_id"])

    op.create_table(
        "debt_reminder_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("debt_id", sa.Uuid(), sa.ForeignKey("debts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reminder_key", sa.String(128), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("provider_message_id", sa.String(255)),
        *_timestamps(),
        sa.UniqueConstraint("idempotency_key", name="uq_debt_reminder_events_idempotency_key"),
        sa.UniqueConstraint("debt_id", "reminder_key", "channel", name="uq_debt_reminder_events_occurrence"),
        sa.CheckConstraint("length(trim(reminder_key)) > 0 AND length(trim(channel)) > 0 AND length(trim(idempotency_key)) > 0", name="ck_debt_reminder_events_keys_nonempty"),
    )
    op.create_index("ix_debt_reminder_events_debt_id", "debt_reminder_events", ["debt_id"])
    op.create_index("ix_debt_reminder_events_pending", "debt_reminder_events", ["sent_at", "scheduled_for"])

    op.create_table(
        "terms_acceptances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("terms_version", sa.String(64), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("acceptance_source", sa.String(32), nullable=False),
        sa.Column("document_sha256", sa.String(64)),
        sa.Column("ip_address", sa.String(45)),
        sa.Column("user_agent", sa.Text()),
        sa.Column("request_id", sa.String(128)),
        *_timestamps(),
        sa.UniqueConstraint("user_id", "terms_version", name="uq_terms_acceptances_user_version"),
        sa.CheckConstraint("length(trim(terms_version)) > 0 AND length(trim(acceptance_source)) > 0", name="ck_terms_acceptances_identity_nonempty"),
        sa.CheckConstraint("document_sha256 IS NULL OR length(document_sha256) = 64", name="ck_terms_acceptances_document_hash_length"),
    )
    op.create_index("ix_terms_acceptances_user_accepted_at", "terms_acceptances", ["user_id", "accepted_at"])


def downgrade():
    # A downgrade must not silently erase financial allocations or consent.
    # Check every new table before issuing any DDL (SQLite DDL is not atomic).
    if op.get_context().as_sql:
        raise RuntimeError("Debt downgrade requires an online emptiness check.")
    connection = op.get_bind()
    tables = ("debt_repayments", "debt_reminder_events", "terms_acceptances", "debts")
    for name in tables:
        if connection.execute(sa.text(f"SELECT 1 FROM {name} LIMIT 1")).first():
            raise RuntimeError("Debt foundation contains data; an approved archival/migration plan is required before downgrade.")
    for name in tables:
        op.drop_table(name)
