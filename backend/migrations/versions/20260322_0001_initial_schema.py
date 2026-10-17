"""initial schema

Revision ID: 20260322_0001
Revises:
Create Date: 2026-03-22 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "20260322_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Explicit checked creation in upgrade owns these types; table hooks must not
# issue a second CREATE TYPE on PostgreSQL. SQLite retains VARCHAR semantics.
user_status = postgresql.ENUM("active", "inactive", "blocked", name="user_status", create_type=False)
cabinet_status = postgresql.ENUM("active", "inactive", "maintenance", name="cabinet_status", create_type=False)
qr_access_token_status = postgresql.ENUM("valid", "used", "expired", "revoked", name="qr_access_token_status", create_type=False)
shopping_session_status = postgresql.ENUM(
    "active",
    "created",
    "authorized",
    "unlocked",
    "shopping",
    "pending_checkout",
    "completed",
    "cancelled",
    "failed",
    name="shopping_session_status",
    create_type=False,
)
order_status = postgresql.ENUM("draft", "confirmed", "completed", "cancelled", name="order_status", create_type=False)
order_payment_status = postgresql.ENUM("unpaid", "paid", "failed", "refunded", name="order_payment_status", create_type=False)
device_event_type = postgresql.ENUM(
    "unlock_sent",
    "unlock_failed",
    "door_opened",
    "door_closed",
    "cart_ready",
    "device_online",
    "device_offline",
    name="device_event_type",
    create_type=False,
)
wallet_transaction_type = postgresql.ENUM(
    "topup",
    "debit",
    "refund",
    "adjustment",
    name="wallet_transaction_type",
    create_type=False,
)
wallet_transaction_status = postgresql.ENUM(
    "pending",
    "completed",
    "failed",
    "canceled",
    name="wallet_transaction_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    for enum_type in (
        user_status,
        cabinet_status,
        qr_access_token_status,
        shopping_session_status,
        order_status,
        order_payment_status,
        device_event_type,
        wallet_transaction_type,
        wallet_transaction_status,
    ):
        enum_type.create(bind, checkfirst=True)

    op.create_table(
        "cabinets",
        sa.Column("cabinet_code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("device_code", sa.String(length=100), nullable=True),
        sa.Column("device_api_key_hash", sa.String(length=255), nullable=True),
        sa.Column("status", cabinet_status, nullable=False, server_default="active"),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_cabinets_cabinet_code"), "cabinets", ["cabinet_code"], unique=True)
    op.create_index(op.f("ix_cabinets_device_code"), "cabinets", ["device_code"], unique=True)

    op.create_table(
        "users",
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("phone_number", sa.String(length=20), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("status", user_status, nullable=False, server_default="active"),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("phone_number"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "wallets",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("balance", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="VND"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )

    op.create_table(
        "qr_access_tokens",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.String(length=128), nullable=False),
        sa.Column("status", qr_access_token_status, nullable=False, server_default="valid"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_qr_access_tokens_token"), "qr_access_tokens", ["token"], unique=True)

    op.create_table(
        "shopping_sessions",
        sa.Column("session_code", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("qr_token_id", sa.Uuid(), nullable=True),
        sa.Column("status", shopping_session_status, nullable=False, server_default="created"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["qr_token_id"], ["qr_access_tokens.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("qr_token_id"),
    )
    op.create_index(op.f("ix_shopping_sessions_session_code"), "shopping_sessions", ["session_code"], unique=True)

    op.create_table(
        "orders",
        sa.Column("order_code", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("wallet_id", sa.Uuid(), nullable=True),
        sa.Column("status", order_status, nullable=False, server_default="draft"),
        sa.Column("payment_status", order_payment_status, nullable=False, server_default="unpaid"),
        sa.Column("subtotal_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("discount_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("final_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("refunded_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="VND"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["session_id"], ["shopping_sessions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["wallet_id"], ["wallets.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id"),
    )
    op.create_index(op.f("ix_orders_order_code"), "orders", ["order_code"], unique=True)
    op.create_index(op.f("ix_orders_idempotency_key"), "orders", ["idempotency_key"], unique=True)

    op.create_table(
        "order_items",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("sku_snapshot", sa.String(length=100), nullable=False),
        sa.Column("product_name_snapshot", sa.String(length=255), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "device_events",
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("device_type", sa.String(length=50), nullable=False),
        sa.Column("device_code", sa.String(length=100), nullable=False),
        sa.Column("event_type", device_event_type, nullable=False),
        sa.Column("correlation_id", sa.String(length=100), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["shopping_sessions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "wallet_transactions",
        sa.Column("wallet_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("transaction_code", sa.String(length=64), nullable=False),
        sa.Column("transaction_type", wallet_transaction_type, nullable=False),
        sa.Column("status", wallet_transaction_status, nullable=False, server_default="pending"),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_before", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(12, 2), nullable=False),
        sa.Column("reference_type", sa.String(length=50), nullable=True),
        sa.Column("reference_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["wallet_id"], ["wallets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wallet_transactions_transaction_code"), "wallet_transactions", ["transaction_code"], unique=True)
    op.create_index(op.f("ix_wallet_transactions_wallet_id"), "wallet_transactions", ["wallet_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_wallet_transactions_wallet_id"), table_name="wallet_transactions")
    op.drop_index(op.f("ix_wallet_transactions_transaction_code"), table_name="wallet_transactions")
    op.drop_table("wallet_transactions")
    op.drop_table("device_events")
    op.drop_table("order_items")
    op.drop_index(op.f("ix_orders_idempotency_key"), table_name="orders")
    op.drop_index(op.f("ix_orders_order_code"), table_name="orders")
    op.drop_table("orders")
    op.drop_index(op.f("ix_shopping_sessions_session_code"), table_name="shopping_sessions")
    op.drop_table("shopping_sessions")
    op.drop_index(op.f("ix_qr_access_tokens_token"), table_name="qr_access_tokens")
    op.drop_table("qr_access_tokens")
    op.drop_table("wallets")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
    op.drop_index(op.f("ix_cabinets_device_code"), table_name="cabinets")
    op.drop_index(op.f("ix_cabinets_cabinet_code"), table_name="cabinets")
    op.drop_table("cabinets")

    bind = op.get_bind()
    for enum_name in (
        "wallet_transaction_status",
        "wallet_transaction_type",
        "device_event_type",
        "order_payment_status",
        "order_status",
        "shopping_session_status",
        "qr_access_token_status",
        "cabinet_status",
        "user_status",
    ):
        if bind.dialect.name == "postgresql":
            op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))
