"""index columns filtered on hot request paths

Revision ID: 20260929_0005
Revises: 20260414_0004
Create Date: 2026-09-29 12:00:00
"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "20260929_0005"
down_revision: Union[str, Sequence[str], None] = "20260414_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEXES = (
    ("ix_device_events_cabinet_id_correlation_id", "device_events", ["cabinet_id", "correlation_id"]),
    ("ix_device_events_cabinet_id_created_at", "device_events", ["cabinet_id", "created_at"]),
    ("ix_device_events_session_id_event_type", "device_events", ["session_id", "event_type"]),
    ("ix_shopping_sessions_cabinet_id_status", "shopping_sessions", ["cabinet_id", "status"]),
    ("ix_shopping_sessions_user_id_status", "shopping_sessions", ["user_id", "status"]),
    ("ix_qr_access_tokens_user_id_cabinet_id_status", "qr_access_tokens", ["user_id", "cabinet_id", "status"]),
    ("ix_order_items_order_id", "order_items", ["order_id"]),
    ("ix_orders_user_id", "orders", ["user_id"]),
    ("ix_wallet_transactions_order_id", "wallet_transactions", ["order_id"]),
)


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
