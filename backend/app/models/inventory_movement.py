from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class InventoryMovement(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory_movements"

    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    cabinet_inventory_id = mapped_column(
        ForeignKey("cabinet_inventory.id", ondelete="SET NULL"), nullable=True, index=True
    )
    product_id = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False, index=True)
    session_id = mapped_column(ForeignKey("shopping_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    order_id = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True)
    refill_log_id = mapped_column(
        ForeignKey("cabinet_refill_logs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_user_id = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    movement_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_before: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    cabinet = relationship("Cabinet", back_populates="inventory_movements")
    inventory_item = relationship("CabinetInventory", back_populates="movements")
    product = relationship("Product", back_populates="inventory_movements")
    shopping_session = relationship("ShoppingSession", back_populates="inventory_movements")
    order = relationship("Order", back_populates="inventory_movements")
    refill_log = relationship("CabinetRefillLog", back_populates="inventory_movements")
    actor_user = relationship("User", back_populates="inventory_movements")
