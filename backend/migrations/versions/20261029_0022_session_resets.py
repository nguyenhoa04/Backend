"""Durable administrative reset commands/tombstones; no data updates or runtime activation."""
from alembic import op
import sqlalchemy as sa

revision = "20261029_0022"
down_revision = "20261022_0021"
branch_labels = depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        # Must commit the enum addition before it can be used by later requests.
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE shopping_session_status ADD VALUE IF NOT EXISTS 'reset_pending'")
    op.create_table("session_resets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=False),
        sa.Column("session_code", sa.String(32), nullable=False),
        sa.Column("previous_status", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("state", sa.String(32), nullable=False, server_default="RESET_PENDING"),
        sa.Column("gateway_error", sa.String(255)),
        sa.Column("gateway_receipt", sa.JSON()),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column("hard_deleted_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_by_admin_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_session_resets_cabinet_id", "session_resets", ["cabinet_id"])


def downgrade():
    # Tombstones prevent late event replay, including after demo deletion.
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM session_resets")):
        raise RuntimeError("Cannot remove session reset tombstones/audit history.")
    op.drop_index("ix_session_resets_cabinet_id", table_name="session_resets")
    op.drop_table("session_resets")
    # PostgreSQL enum values are intentionally not destructively rewritten.
