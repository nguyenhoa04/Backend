from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CabinetSlot(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cabinet_slots"
    __table_args__ = (
        UniqueConstraint("shelf_id", "slot_code", name="uq_cabinet_slots_shelf_code"),
        CheckConstraint("capacity >= 0", name="ck_cabinet_slots_capacity_non_negative"),
    )

    shelf_id = mapped_column(ForeignKey("cabinet_shelves.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=True, index=True)
    slot_code: Mapped[str] = mapped_column(String(50), nullable=False)
    sensor_channel: Mapped[str | None] = mapped_column(String(50), nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    camera_roi_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)

    shelf = relationship("CabinetShelf", back_populates="slots")
    product = relationship("Product", back_populates="slots")
