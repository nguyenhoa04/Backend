"""add wallet transaction idempotency key

Revision ID: 20260322_0002
Revises: 20260322_0001
Create Date: 2026-03-22 00:30:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260322_0002"
down_revision: Union[str, Sequence[str], None] = "20260322_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("wallet_transactions", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.create_index(op.f("ix_wallet_transactions_idempotency_key"), "wallet_transactions", ["idempotency_key"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_wallet_transactions_idempotency_key"), table_name="wallet_transactions")
    op.drop_column("wallet_transactions", "idempotency_key")
