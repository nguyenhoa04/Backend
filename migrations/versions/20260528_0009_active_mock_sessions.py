"""active mock sessions

Revision ID: 20260528_0009
Revises: 20260513_0008
Create Date: 2026-05-28 00:09:00
"""

from typing import Sequence, Union

from alembic import op


revision: str = "20260528_0009"
down_revision: Union[str, Sequence[str], None] = "20260513_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TYPE shopping_session_status ADD VALUE IF NOT EXISTS 'active'")


def downgrade() -> None:
    # PostgreSQL enum values cannot be removed safely without rebuilding the type.
    pass
