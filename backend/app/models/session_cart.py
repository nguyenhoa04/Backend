from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SessionCart(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "session_carts"
    __table_args__ = (
        CheckConstraint("total_quantity >= 0", name="ck_session_carts_total_quantity_non_negative"),
        CheckConstraint("cart_version >= 0", name="ck_session_carts_cart_version_non_negative"),
    )

    session_id = mapped_column(
        ForeignKey("shopping_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    snapshot_version: Mapped[str] = mapped_column(String(255), nullable=False)
    # Monotonic UI projection revision. SESSION_FINAL derives its authoritative
    # version from complete CONFIRMED DeviceEvent groups, never this column.
    cart_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open", nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="pi", server_default="pi", nullable=False)
    total_quantity: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("0.00"), server_default="0.00", nullable=False
    )

    shopping_session = relationship("ShoppingSession", back_populates="cart")
    items = relationship("SessionCartItem", back_populates="cart", cascade="all, delete-orphan")


class SessionCartItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "session_cart_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_session_cart_items_quantity_positive"),
        UniqueConstraint("cart_id", "sku_snapshot", name="uq_session_cart_items_cart_sku"),
    )

    cart_id = mapped_column(ForeignKey("session_carts.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True)
    sku_snapshot: Mapped[str] = mapped_column(String(100), nullable=False)
    product_name_snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit_weight_grams: Mapped[float] = mapped_column(nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    cart = relationship("SessionCart", back_populates="items")
    product = relationship("Product", back_populates="cart_items")
