"""rename enum labels to the member names the models store

The models map Python enums with SQLAlchemy's default, which stores member NAMES
("ACTIVE"), but migrations 0001-0004 created the Postgres enum types with the
lowercase VALUES ("active"), so every insert into a migrated database failed.
user_role is the exception: its model stores values, and it already matches.

Renaming labels (instead of editing the earlier migrations) also repairs any
database that already ran 0001-0005. The API is unaffected: it serializes enum
values ("active") either way.

Revision ID: 20260930_0006
Revises: 20260929_0005
Create Date: 2026-09-30 09:00:00
"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "20260930_0006"
down_revision: Union[str, Sequence[str], None] = "20260929_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Postgres enum type -> labels as created by 0001-0004. Each is renamed to label.upper().
ENUM_LABELS: dict[str, tuple[str, ...]] = {
    "user_status": ("active", "inactive", "blocked"),
    "cabinet_status": ("active", "inactive", "maintenance"),
    "qr_access_token_status": ("valid", "used", "expired", "revoked"),
    "registration_qr_token_status": ("active", "revoked", "expired"),
    "shopping_session_status": (
        "created",
        "authorized",
        "unlocked",
        "shopping",
        "pending_checkout",
        "completed",
        "cancelled",
        "failed",
    ),
    "order_status": ("draft", "confirmed", "completed", "cancelled"),
    "order_payment_status": ("unpaid", "paid", "failed", "refunded"),
    "device_event_type": (
        "unlock_sent",
        "unlock_failed",
        "door_opened",
        "door_closed",
        "cart_ready",
        "device_online",
        "device_offline",
    ),
    "wallet_transaction_type": ("topup", "debit", "refund", "adjustment"),
    "wallet_transaction_status": ("pending", "completed", "failed", "canceled"),
}


def _rename(to_upper: bool) -> None:
    # Only Postgres has named enum types; elsewhere enums are plain strings.
    if op.get_bind().dialect.name != "postgresql":
        return
    for type_name, labels in ENUM_LABELS.items():
        for label in labels:
            old, new = (label, label.upper()) if to_upper else (label.upper(), label)
            op.execute(f"ALTER TYPE {type_name} RENAME VALUE '{old}' TO '{new}'")


def upgrade() -> None:
    _rename(to_upper=True)


def downgrade() -> None:
    _rename(to_upper=False)
