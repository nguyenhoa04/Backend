"""registration qr tokens

Revision ID: 20260414_0003
Revises: 20260322_0002
Create Date: 2026-04-14 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "20260414_0003"
down_revision: Union[str, Sequence[str], None] = "20260322_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


registration_qr_token_status = postgresql.ENUM(
    "active",
    "revoked",
    "expired",
    name="registration_qr_token_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    registration_qr_token_status.create(bind, checkfirst=True)

    op.create_table(
        "registration_qr_tokens",
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.String(length=128), nullable=False),
        sa.Column("status", registration_qr_token_status, nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_registration_qr_tokens_token"), "registration_qr_tokens", ["token"], unique=True)
    op.create_index(op.f("ix_registration_qr_tokens_cabinet_id"), "registration_qr_tokens", ["cabinet_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_registration_qr_tokens_cabinet_id"), table_name="registration_qr_tokens")
    op.drop_index(op.f("ix_registration_qr_tokens_token"), table_name="registration_qr_tokens")
    op.drop_table("registration_qr_tokens")

    bind = op.get_bind()
    registration_qr_token_status.drop(bind, checkfirst=True)

