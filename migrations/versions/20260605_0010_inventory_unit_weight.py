"""add unit weight to cabinet inventory

Revision ID: 20260605_0010
Revises: 20260528_0009
Create Date: 2026-06-05 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260605_0010"
down_revision: Union[str, Sequence[str], None] = "20260528_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "cabinet_inventory",
        sa.Column("unit_weight_grams", sa.Float(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("cabinet_inventory", "unit_weight_grams")
