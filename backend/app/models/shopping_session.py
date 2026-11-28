import enum
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ShoppingSessionStatus(str, enum.Enum):
    ACTIVE = "active"
    CREATED = "created"
    AUTHORIZED = "authorized"
    UNLOCKED = "unlocked"
    SHOPPING = "shopping"
    PENDING_CHECKOUT = "pending_checkout"
    RESET_PENDING = "reset_pending"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class ShoppingSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "shopping_sessions"

    session_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    user_id = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False)
    qr_token_id = mapped_column(
        ForeignKey("qr_access_tokens.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    status: Mapped[ShoppingSessionStatus] = mapped_column(
        Enum(
            ShoppingSessionStatus,
            name="shopping_session_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=ShoppingSessionStatus.CREATED,
        server_default=ShoppingSessionStatus.CREATED.value,
        nullable=False,
    )
    opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    checkout_state: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    checkout_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )

    user = relationship("User", back_populates="shopping_sessions")
    cabinet = relationship("Cabinet", back_populates="shopping_sessions")
    qr_access_token = relationship("QrAccessToken", back_populates="shopping_session")
    order = relationship("Order", back_populates="shopping_session", uselist=False)
    device_events = relationship("DeviceEvent", back_populates="shopping_session")
    cart_snapshots = relationship("SessionCartSnapshot", back_populates="shopping_session")
    cart = relationship("SessionCart", back_populates="shopping_session", uselist=False, cascade="all, delete-orphan")
    inventory_movements = relationship("InventoryMovement", back_populates="shopping_session")

    @property
    def cabinet_code(self) -> str | None:
        return self.cabinet.cabinet_code if self.cabinet else None
