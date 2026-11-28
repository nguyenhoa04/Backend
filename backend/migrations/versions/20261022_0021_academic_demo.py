"""Separate academic demo identity and acknowledgement history; no seed/approval.

Revision ID: 20261022_0021
Revises: 20261019_0020
"""
from alembic import op
import sqlalchemy as sa

revision = "20261022_0021"
down_revision = "20261019_0020"
branch_labels = depends_on = None


def upgrade():
    op.create_table("academic_demo_environment",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instance_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("database_path", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id=1"))
    op.create_table("academic_demo_acknowledgements",
        sa.Column("sequence", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("instance_id", sa.Uuid(), sa.ForeignKey("academic_demo_environment.instance_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("purpose", sa.String(24), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("document_sha256", sa.String(64), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "purpose", "version", "document_sha256", "action"),
        sa.CheckConstraint("length(document_sha256)=64 AND length(trim(version)) BETWEEN 1 AND 64"),
        sa.CheckConstraint("(purpose IN ('terms','privacy','purchase') AND action='demo_acknowledged') OR (purpose='research_preference' AND action IN ('demo_opt_in','demo_withdrawn'))"))
    if op.get_bind().dialect.name == "sqlite":
        for table in ("academic_demo_environment", "academic_demo_acknowledgements"):
            for operation in ("UPDATE", "DELETE"):
                op.execute(f"CREATE TRIGGER {table}_{operation.lower()}_immutable BEFORE {operation} ON {table} "
                           "BEGIN SELECT RAISE(ABORT, 'Demo history is immutable'); END")


def downgrade():
    connection = op.get_bind()
    for table in ("academic_demo_acknowledgements", "academic_demo_environment"):
        if connection.scalar(sa.text(f"SELECT count(*) FROM {table}")):
            raise RuntimeError("Demo history exists; preserve the database instead of downgrading.")
    op.drop_table("academic_demo_acknowledgements")
    op.drop_table("academic_demo_environment")
