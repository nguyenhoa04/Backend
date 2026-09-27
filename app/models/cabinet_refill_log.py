from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CabinetRefillLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cabinet_refill_logs"

    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    admin_user_id = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    cabinet = relationship("Cabinet", back_populates="refill_logs")
    admin_user = relationship("User")
    items = relationship(
        "CabinetRefillLogItem",
        back_populates="refill_log",
        cascade="all, delete-orphan",
    )
    inventory_movements = relationship("InventoryMovement", back_populates="refill_log")
