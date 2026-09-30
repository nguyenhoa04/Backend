from decimal import Decimal

from sqlalchemy import Boolean, Float, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Product(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    ai_class: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, nullable=True)
    unit: Mapped[str] = mapped_column(String(30), default="box", server_default="box", nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit_weight_grams: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    weight_tolerance_grams: Mapped[float] = mapped_column(Float, default=10.0, server_default="10", nullable=False)
    weight_mean_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_std_dev_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_min_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_max_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_sample_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)

    inventory_items = relationship("CabinetInventory", back_populates="product")
    slots = relationship("CabinetSlot", back_populates="product")
    cart_items = relationship("SessionCartItem", back_populates="product")
    order_items = relationship("OrderItem", back_populates="product")
    inventory_movements = relationship("InventoryMovement", back_populates="product")
