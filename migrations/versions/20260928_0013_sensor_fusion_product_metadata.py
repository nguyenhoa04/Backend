"""add sensor-fusion product metadata and product interaction event

Revision ID: 20260928_0013
Revises: 20260917_0012
Create Date: 2026-09-28 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260928_0013"
down_revision: Union[str, Sequence[str], None] = "20260917_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("products") as batch_op:
        batch_op.add_column(
            sa.Column(
                "weight_tolerance_grams",
                sa.Float(),
                nullable=False,
                server_default="10",
            )
        )
        batch_op.add_column(sa.Column("weight_mean_grams", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("weight_std_dev_grams", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("weight_min_grams", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("weight_max_grams", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "weight_sample_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )

    # PostgreSQL persists native enum values independently of SQLAlchemy's
    # Python enum. SQLite stores the enum as a length-derived VARCHAR, so the
    # column must grow from the previous longest value (14) to accommodate
    # product_interaction (19).
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "postgresql":
        op.execute(
            "ALTER TYPE device_event_type ADD VALUE IF NOT EXISTS 'product_interaction'"
        )
    elif dialect_name == "sqlite":
        with op.batch_alter_table("device_events") as batch_op:
            batch_op.alter_column(
                "event_type",
                existing_type=sa.String(length=14),
                type_=sa.String(length=19),
                existing_nullable=False,
            )
    op.create_index(
        "uq_device_events_cabinet_correlation",
        "device_events",
        ["cabinet_id", "correlation_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_device_events_cabinet_correlation", table_name="device_events"
    )
    with op.batch_alter_table("products") as batch_op:
        batch_op.drop_column("weight_sample_count")
        batch_op.drop_column("weight_max_grams")
        batch_op.drop_column("weight_min_grams")
        batch_op.drop_column("weight_std_dev_grams")
        batch_op.drop_column("weight_mean_grams")
        batch_op.drop_column("weight_tolerance_grams")
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("device_events") as batch_op:
            batch_op.alter_column(
                "event_type",
                existing_type=sa.String(length=19),
                type_=sa.String(length=14),
                existing_nullable=False,
            )
    # Removing a PostgreSQL enum value requires recreating the type and can
    # corrupt historical events, so downgrade intentionally preserves it.
