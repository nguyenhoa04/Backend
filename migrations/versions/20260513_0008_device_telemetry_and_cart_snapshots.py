"""device telemetry and cart snapshots

Revision ID: 20260513_0008
Revises: 20260512_0007
Create Date: 2026-05-13 00:08:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260513_0008"
down_revision: Union[str, Sequence[str], None] = "20260512_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "device_telemetry_raw",
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("sensor_type", sa.String(length=50), nullable=False),
        sa.Column("shelf_id", sa.String(length=50), nullable=True),
        sa.Column("raw_value", sa.Numeric(12, 4), nullable=True),
        sa.Column("normalized_value", sa.Numeric(12, 4), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=True),
        sa.Column("occurred_at_device", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at_backend", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_device_telemetry_raw_cabinet_id"), "device_telemetry_raw", ["cabinet_id"], unique=False)
    op.create_index(op.f("ix_device_telemetry_raw_session_id"), "device_telemetry_raw", ["session_id"], unique=False)
    op.create_index(op.f("ix_device_telemetry_raw_sensor_type"), "device_telemetry_raw", ["sensor_type"], unique=False)
    op.create_index(
        op.f("ix_device_telemetry_raw_received_at_backend"),
        "device_telemetry_raw",
        ["received_at_backend"],
        unique=False,
    )
    op.create_index(
        "ix_device_telemetry_raw_cabinet_sensor",
        "device_telemetry_raw",
        ["cabinet_id", "sensor_type"],
        unique=False,
    )
    op.create_index(
        "ix_device_telemetry_raw_session_sensor",
        "device_telemetry_raw",
        ["session_id", "sensor_type"],
        unique=False,
    )

    op.create_table(
        "session_cart_snapshots",
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("items_json", sa.JSON(), nullable=False),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("review_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["session_id"], ["shopping_sessions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_session_cart_snapshots_session_id"), "session_cart_snapshots", ["session_id"], unique=False)
    op.create_index(
        "ix_session_cart_snapshots_session_created",
        "session_cart_snapshots",
        ["session_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_session_cart_snapshots_session_created", table_name="session_cart_snapshots")
    op.drop_index(op.f("ix_session_cart_snapshots_session_id"), table_name="session_cart_snapshots")
    op.drop_table("session_cart_snapshots")

    op.drop_index("ix_device_telemetry_raw_session_sensor", table_name="device_telemetry_raw")
    op.drop_index("ix_device_telemetry_raw_cabinet_sensor", table_name="device_telemetry_raw")
    op.drop_index(op.f("ix_device_telemetry_raw_received_at_backend"), table_name="device_telemetry_raw")
    op.drop_index(op.f("ix_device_telemetry_raw_sensor_type"), table_name="device_telemetry_raw")
    op.drop_index(op.f("ix_device_telemetry_raw_session_id"), table_name="device_telemetry_raw")
    op.drop_index(op.f("ix_device_telemetry_raw_cabinet_id"), table_name="device_telemetry_raw")
    op.drop_table("device_telemetry_raw")
