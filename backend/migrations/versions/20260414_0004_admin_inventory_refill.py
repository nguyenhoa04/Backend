"""admin inventory refill foundation

Revision ID: 20260414_0004
Revises: 20260414_0003
Create Date: 2026-04-14 12:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "20260414_0004"
down_revision: Union[str, Sequence[str], None] = "20260414_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


user_role = postgresql.ENUM("customer", "admin", name="user_role", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    user_role.create(bind, checkfirst=True)

    op.add_column(
        "users",
        sa.Column("role", user_role, nullable=False, server_default="customer"),
    )

    op.create_table(
        "cabinet_inventory",
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=100), nullable=False),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("quantity >= 0", name="ck_cabinet_inventory_quantity_non_negative"),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cabinet_id", "sku", name="uq_cabinet_inventory_cabinet_id_sku"),
    )
    op.create_index(op.f("ix_cabinet_inventory_cabinet_id"), "cabinet_inventory", ["cabinet_id"], unique=False)

    op.create_table(
        "cabinet_refill_logs",
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("admin_user_id", sa.Uuid(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["admin_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_cabinet_refill_logs_admin_user_id"), "cabinet_refill_logs", ["admin_user_id"], unique=False)
    op.create_index(op.f("ix_cabinet_refill_logs_cabinet_id"), "cabinet_refill_logs", ["cabinet_id"], unique=False)

    op.create_table(
        "cabinet_refill_log_items",
        sa.Column("refill_log_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=100), nullable=False),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("quantity_added", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("quantity_added > 0", name="ck_cabinet_refill_log_items_quantity_added_positive"),
        sa.ForeignKeyConstraint(["refill_log_id"], ["cabinet_refill_logs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_cabinet_refill_log_items_refill_log_id"), "cabinet_refill_log_items", ["refill_log_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_cabinet_refill_log_items_refill_log_id"), table_name="cabinet_refill_log_items")
    op.drop_table("cabinet_refill_log_items")

    op.drop_index(op.f("ix_cabinet_refill_logs_cabinet_id"), table_name="cabinet_refill_logs")
    op.drop_index(op.f("ix_cabinet_refill_logs_admin_user_id"), table_name="cabinet_refill_logs")
    op.drop_table("cabinet_refill_logs")

    op.drop_index(op.f("ix_cabinet_inventory_cabinet_id"), table_name="cabinet_inventory")
    op.drop_table("cabinet_inventory")

    op.drop_column("users", "role")

    bind = op.get_bind()
    user_role.drop(bind, checkfirst=True)
