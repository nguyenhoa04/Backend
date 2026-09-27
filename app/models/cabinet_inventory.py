from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, Float, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CabinetInventory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cabinet_inventory"
    __table_args__ = (
        UniqueConstraint("cabinet_id", "sku", name="uq_cabinet_inventory_cabinet_id_sku"),
        UniqueConstraint("cabinet_id", "product_id", name="uq_cabinet_inventory_cabinet_product"),
        CheckConstraint("quantity >= 0", name="ck_cabinet_inventory_quantity_non_negative"),
    )

    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id: Mapped[UUID] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit_weight_grams: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    cabinet = relationship("Cabinet", back_populates="inventory_items")
    product = relationship("Product", back_populates="inventory_items")
    movements = relationship("InventoryMovement", back_populates="inventory_item")
