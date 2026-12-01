import enum
from decimal import Decimal
from typing import Optional

from sqlalchemy import Enum, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class OrderStatus(str, enum.Enum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class OrderPaymentStatus(str, enum.Enum):
    UNPAID = "unpaid"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    FAILED = "failed"
    REFUNDED = "refunded"


class Order(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "orders"

    order_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, index=True, nullable=True)
    session_id = mapped_column(
        ForeignKey("shopping_sessions.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    user_id = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    wallet_id = mapped_column(ForeignKey("wallets.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[OrderStatus] = mapped_column(
        Enum(
            OrderStatus,
            name="order_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=OrderStatus.DRAFT,
        server_default=OrderStatus.DRAFT.value,
        nullable=False,
    )
    payment_status: Mapped[OrderPaymentStatus] = mapped_column(
        Enum(
            OrderPaymentStatus,
            name="order_payment_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=OrderPaymentStatus.UNPAID,
        server_default=OrderPaymentStatus.UNPAID.value,
        nullable=False,
    )
    subtotal_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )
    final_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )
    refunded_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(10), default="VND", server_default="VND", nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    user = relationship("User", back_populates="orders")
    shopping_session = relationship("ShoppingSession", back_populates="order")
    wallet = relationship("Wallet", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    wallet_transactions = relationship("WalletTransaction", back_populates="order")
    payos_payments = relationship("PayosPayment", back_populates="order", cascade="all, delete-orphan")
    payment_attempts = relationship(
        "PaymentAttempt",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="PaymentAttempt.created_at.desc()",
    )
    inventory_movements = relationship("InventoryMovement", back_populates="order")
