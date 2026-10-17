"""Collectible write-off audit and additive wallet ledger type.

Revision ID: 20261016_0017
Revises: 20261016_0016
No historical money or audit rows are changed.
"""
from alembic import op
import sqlalchemy as sa


revision = "20261016_0017"
down_revision = "20261016_0016"
branch_labels = depends_on = None

OLD_CHECK = "(status = 'WRITTEN_OFF' AND written_off_at IS NOT NULL) OR (status != 'WRITTEN_OFF' AND written_off_at IS NULL)"
NEW_CHECK = "status != 'WRITTEN_OFF' OR written_off_at IS NOT NULL"


def _replace_check(expression):
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        op.drop_constraint("ck_debts_write_off_audit", "debts", type_="check")
        op.create_check_constraint("ck_debts_write_off_audit", "debts", expression)
        return

    # SQLite needs a table rebuild. Keep FK enforcement enabled, defer it only
    # during the rebuild, and validate the complete graph before releasing the
    # savepoint. Do not leave SQLite's deferred DROP TABLE violation counter set
    # after the identically named parent has been restored.
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Repair existing foreign-key violations before debt migration.")
    if connection.exec_driver_sql("PRAGMA defer_foreign_keys").scalar():
        raise RuntimeError("Debt migration requires no pre-existing deferred foreign keys.")
    connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    try:
        with connection.begin_nested():
            with op.batch_alter_table("debts", recreate="always") as batch:
                batch.drop_constraint("ck_debts_write_off_audit", type_="check")
                batch.create_check_constraint("ck_debts_write_off_audit", expression)
            if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise RuntimeError("Debt migration foreign-key validation failed.")
            connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")
    finally:
        connection.exec_driver_sql("PRAGMA defer_foreign_keys=OFF")


def upgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Debt repayment migration requires online validation.")
    _replace_check(NEW_CHECK)
    if op.get_bind().dialect.name == "postgresql":
        # No use of the new value until the migration transaction commits.
        op.execute("ALTER TYPE wallet_transaction_type ADD VALUE IF NOT EXISTS 'debt_repayment'")


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Debt repayment downgrade requires online validation.")
    connection = op.get_bind()
    if (connection.execute(sa.text("SELECT 1 FROM debts WHERE status != 'WRITTEN_OFF' AND written_off_at IS NOT NULL LIMIT 1")).first()
            or connection.execute(sa.text("SELECT 1 FROM wallet_transactions WHERE transaction_type = 'debt_repayment' LIMIT 1")).first()
            or connection.execute(sa.text("SELECT 1 FROM debt_repayments LIMIT 1")).first()):
        raise RuntimeError("Debt repayment contains data requiring the new schema; downgrade refused.")
    _replace_check(OLD_CHECK)
    # PostgreSQL cannot remove enum labels safely. Retain the unused additive
    # label rather than rebuilding the ledger/type or rewriting history.
