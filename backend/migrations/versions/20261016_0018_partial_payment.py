"""Add the partial order payment state without rewriting financial history.

Revision ID: 20261016_0018
Revises: 20261016_0017
"""
from alembic import op
import sqlalchemy as sa


revision = "20261016_0018"
down_revision = "20261016_0017"
branch_labels = depends_on = None


def upgrade():
    # SQLite's existing enum VARCHAR has no length enforcement or type CHECK.
    # PostgreSQL can append this label transactionally; use it after commit.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE order_payment_status ADD VALUE IF NOT EXISTS 'partially_paid'")


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Partial payment downgrade requires online validation.")
    connection = op.get_bind()
    if (connection.execute(sa.text("SELECT 1 FROM orders WHERE payment_status = 'partially_paid' LIMIT 1")).first()
            or connection.execute(sa.text("SELECT 1 FROM debts LIMIT 1")).first()):
        raise RuntimeError("Partial payment settlement contains data requiring the current logic; downgrade refused.")
    # Keep the unused PostgreSQL enum label. Removing it would rewrite the
    # order type/table and is unnecessary for a safe, data-preserving rollback.
