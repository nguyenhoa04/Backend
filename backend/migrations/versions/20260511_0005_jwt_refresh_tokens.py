"""jwt refresh tokens and user roles

Revision ID: 20260511_0005
Revises: 20260414_0004
Create Date: 2026-05-11 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260511_0005"
down_revision: Union[str, Sequence[str], None] = "20260414_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TYPE user_role RENAME VALUE 'customer' TO 'user'")
        op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'operator'")

    else:
        # Native enum rename already updates PostgreSQL values and defaults.
        # Comparing it with the removed label is invalid even on an empty table.
        op.execute("UPDATE users SET role = 'user' WHERE role = 'customer'")

    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "role",
            existing_type=sa.Enum("user", "admin", "operator", name="user_role"),
            server_default="user",
            existing_nullable=False,
        )

    op.create_table(
        "refresh_tokens",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_refresh_tokens_token_hash"), "refresh_tokens", ["token_hash"], unique=True)
    op.create_index(op.f("ix_refresh_tokens_user_id"), "refresh_tokens", ["user_id"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM users WHERE CAST(role AS TEXT) = 'operator' LIMIT 1")).first():
        raise RuntimeError("Operator users require the current role semantics; downgrade refused.")
    if bind.dialect.name == "postgresql":
        # Rename before using the old label. Retain the unused additive operator
        # label instead of rebuilding the type or remapping any user's role.
        op.execute("ALTER TYPE user_role RENAME VALUE 'user' TO 'customer'")
    else:
        op.execute("UPDATE users SET role = 'customer' WHERE role = 'user'")

    op.drop_index(op.f("ix_refresh_tokens_user_id"), table_name="refresh_tokens")
    op.drop_index(op.f("ix_refresh_tokens_token_hash"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")

    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "role",
            existing_type=sa.Enum("user", "admin", "operator", name="user_role"),
            server_default="customer",
            existing_nullable=False,
        )
