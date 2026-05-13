from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, JSON, Numeric, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDPrimaryKeyMixin


class SessionCartSnapshot(UUIDPrimaryKeyMixin, Base):
    """Audit record of cart inference snapshots for a shopping session.

    Distinct from orders/order_items (the business record).
    This table stores:
    - Pi-inferred carts (source="pi") pushed via POST /temp-cart
    - Finalized carts (source="pi" or "backend") submitted via finalize-cart
    - Admin-corrected carts (source="admin") if applicable in the future

    Why separate from orders:
    - An order is created only once (finalize-cart). Snapshots accumulate throughout the session.
    - Snapshots capture intermediate Pi inferences before the final checkout.
    - If a dispute arises, snapshots show the cart progression.
    - If Pi re-inferred the cart multiple times, all versions are preserved.
    """

    __tablename__ = "session_cart_snapshots"

    # Session FK — SET NULL on delete so snapshots survive if session is deleted
    session_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("shopping_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Who submitted this snapshot
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="Origin of the snapshot: pi, backend, admin",
    )

    # Cart contents as JSON for full audit
    items_json: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        comment="Serialized list of cart items at snapshot time",
    )

    # Financial summary
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
        comment="Total cart value computed at snapshot time",
    )

    # Inference quality
    confidence: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(5, 4),
        nullable=True,
        comment="Confidence score from Pi inference (0.0000–1.0000), null if not applicable",
    )

    # Review flag for manual audit
    review_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="True if this snapshot requires manual review (low confidence, dispute, etc.)",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    shopping_session = relationship("ShoppingSession", back_populates="cart_snapshots")

    __table_args__ = (
        Index("ix_session_cart_snapshots_session_created", "session_id", "created_at"),
    )
