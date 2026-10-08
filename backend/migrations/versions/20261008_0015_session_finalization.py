"""Ordered session-final barrier and durable checkout lifecycle."""
from alembic import op
import sqlalchemy as sa

revision = "20261008_0015"
down_revision = "20261006_0014"
branch_labels = depends_on = None


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for value in ("checkout_started", "door_open_warning", "stuck_open"):
                op.execute(f"ALTER TYPE device_event_type ADD VALUE IF NOT EXISTS '{value}'")
    with op.batch_alter_table("device_events") as batch:
        batch.add_column(sa.Column("interaction_sequence", sa.Integer(), nullable=True))
        batch.create_unique_constraint("uq_device_events_session_sequence", ["session_id", "interaction_sequence"])
    with op.batch_alter_table("shopping_sessions") as batch:
        batch.add_column(sa.Column("checkout_state", sa.String(32), nullable=True))
        batch.add_column(sa.Column("checkout_version", sa.Integer(), server_default="0", nullable=False))
    op.create_table("session_finalizations",
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("shopping_sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("final_event_id", sa.String(128), unique=True, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade():
    op.drop_table("session_finalizations")
    with op.batch_alter_table("shopping_sessions") as batch:
        batch.drop_column("checkout_version")
        batch.drop_column("checkout_state")
    with op.batch_alter_table("device_events") as batch:
        batch.drop_constraint("uq_device_events_session_sequence", type_="unique")
        batch.drop_column("interaction_sequence")
    # PostgreSQL enum labels are retained; removing them requires rebuilding the
    # type and can invalidate historical device events.
