from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CabinetRefillLogItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cabinet_refill_log_items"
    __table_args__ = (
        CheckConstraint("quantity_added > 0", name="ck_cabinet_refill_log_items_quantity_added_positive"),
    )

    refill_log_id = mapped_column(ForeignKey("cabinet_refill_logs.id", ondelete="CASCADE"), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    quantity_added: Mapped[int] = mapped_column(Integer, nullable=False)

    refill_log = relationship("CabinetRefillLog", back_populates="items")
