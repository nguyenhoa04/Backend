"""wallet transactions ledger fields

Revision ID: 20260512_0007
Revises: 20260511_0006
Create Date: 2026-05-12 00:07:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260512_0007"
down_revision: Union[str, Sequence[str], None] = "20260511_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


wallet_transaction_direction = sa.Enum("credit", "debit", name="wallet_transaction_direction")


def upgrade() -> None:
    bind = op.get_bind()
    wallet_transaction_direction.create(bind, checkfirst=True)

    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                "ALTER TYPE wallet_transaction_type ADD VALUE IF NOT EXISTS 'purchase'"
            )
        )

    with op.batch_alter_table("wallet_transactions") as batch_op:
        batch_op.add_column(sa.Column("user_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("session_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("direction", wallet_transaction_direction, nullable=True))
        batch_op.create_foreign_key(
            "fk_wallet_transactions_user_id_users",
            "users",
            ["user_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_foreign_key(
            "fk_wallet_transactions_session_id_shopping_sessions",
            "shopping_sessions",
            ["session_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_index(op.f("ix_wallet_transactions_user_id"), "wallet_transactions", ["user_id"], unique=False)
    op.create_index(op.f("ix_wallet_transactions_session_id"), "wallet_transactions", ["session_id"], unique=False)
    op.create_index(op.f("ix_wallet_transactions_order_id"), "wallet_transactions", ["order_id"], unique=False)

    op.execute(
        sa.text(
            """
            UPDATE wallet_transactions
            SET user_id = (
                SELECT wallets.user_id
                FROM wallets
                WHERE wallets.id = wallet_transactions.wallet_id
            )
            WHERE user_id IS NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE wallet_transactions
            SET session_id = (
                SELECT orders.session_id
                FROM orders
                WHERE orders.id = wallet_transactions.order_id
            )
            WHERE session_id IS NULL
              AND order_id IS NOT NULL
            """
        )
    )
    direction = """CASE
                WHEN transaction_type IN ('topup', 'refund', 'adjustment') THEN 'credit'
                ELSE 'debit'
            END"""
    if bind.dialect.name == "postgresql":
        direction = f"CAST({direction} AS wallet_transaction_direction)"
    op.execute(
        sa.text(
            f"""
            UPDATE wallet_transactions
            SET direction = {direction}
            WHERE direction IS NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_wallet_transactions_order_id"), table_name="wallet_transactions")
    op.drop_index(op.f("ix_wallet_transactions_session_id"), table_name="wallet_transactions")
    op.drop_index(op.f("ix_wallet_transactions_user_id"), table_name="wallet_transactions")
    with op.batch_alter_table("wallet_transactions") as batch_op:
        batch_op.drop_constraint("fk_wallet_transactions_session_id_shopping_sessions", type_="foreignkey")
        batch_op.drop_constraint("fk_wallet_transactions_user_id_users", type_="foreignkey")
        batch_op.drop_column("direction")
        batch_op.drop_column("session_id")
        batch_op.drop_column("user_id")

    bind = op.get_bind()
    wallet_transaction_direction.drop(bind, checkfirst=True)
