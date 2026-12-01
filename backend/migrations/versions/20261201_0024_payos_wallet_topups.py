"""Durable verified payOS wallet funding, after order-payment integration."""
from alembic import op
import sqlalchemy as sa

revision = "20261201_0024"
down_revision = "20261201_0023"
branch_labels = depends_on = None

STATES = ("CREATING", "PENDING", "PROCESSING", "UNDERPAID", "PAID", "CREDITED",
          "CANCELLED", "EXPIRED", "FAILED", "AMOUNT_MISMATCH")
ACTIVE = "status IN ('CREATING', 'PENDING', 'PROCESSING', 'UNDERPAID')"


def upgrade():
    op.create_table("payos_topups",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("payos_order_code", sa.BigInteger(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.String(100)),
        sa.Column("description", sa.String(9), nullable=False),
        sa.Column("status", sa.Enum(*STATES, name="payos_topup_status", native_enum=False,
            create_constraint=True, length=24), nullable=False, server_default="CREATING"),
        sa.Column("is_sandbox", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("payment_link_id", sa.String(64), unique=True),
        sa.Column("checkout_url", sa.Text()),
        sa.Column("qr_code", sa.Text()),
        sa.Column("account_number", sa.String(50)),
        sa.Column("account_name", sa.String(255)),
        sa.Column("bank_bin", sa.String(20)),
        sa.Column("paid_amount", sa.BigInteger()),
        sa.Column("reference", sa.String(128)),
        sa.Column("transaction_date_time", sa.String(40)),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("credited_at", sa.DateTime(timezone=True)),
        sa.Column("wallet_transaction_id", sa.Uuid(), sa.ForeignKey("wallet_transactions.id", ondelete="RESTRICT"), unique=True),
        sa.Column("wallet_balance_after", sa.Numeric(12, 2)),
        sa.Column("debt_applied", sa.BigInteger()),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("cancellation_reason", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_payos_topup_user_key"),
        sa.CheckConstraint("amount >= 2000 AND amount <= 2147483647", name="ck_payos_topup_amount"),
        sa.CheckConstraint("payos_order_code >= 2147483648 AND payos_order_code <= 4294967295", name="ck_payos_topup_code"),
        sa.CheckConstraint("paid_amount IS NULL OR paid_amount >= 0", name="ck_payos_topup_paid_amount"),
        sa.CheckConstraint("status != 'CREDITED' OR (wallet_transaction_id IS NOT NULL AND credited_at IS NOT NULL "
            "AND paid_amount IS NOT NULL AND paid_amount = amount AND paid_at IS NOT NULL "
            "AND wallet_balance_after IS NOT NULL AND debt_applied IS NOT NULL AND failure_reason IS NULL)",
            name="ck_payos_topup_credit_evidence"))
    for name in ("user_id", "wallet_id", "payos_order_code"):
        op.create_index(f"ix_payos_topups_{name}", "payos_topups", [name], unique=name == "payos_order_code")
    op.create_index("uq_payos_topup_open_wallet", "payos_topups", ["wallet_id"], unique=True,
        sqlite_where=sa.text(ACTIVE), postgresql_where=sa.text(ACTIVE))


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("PayOS top-up downgrade requires online history validation.")
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM payos_topups")):
        raise RuntimeError("PayOS top-up downgrade refused: funding history must be preserved.")
    op.drop_table("payos_topups")
