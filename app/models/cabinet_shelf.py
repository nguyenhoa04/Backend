from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CabinetShelf(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cabinet_shelves"
    __table_args__ = (
        UniqueConstraint("cabinet_id", "shelf_code", name="uq_cabinet_shelves_cabinet_code"),
    )

    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    shelf_code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)

    cabinet = relationship("Cabinet", back_populates="shelves")
    slots = relationship("CabinetSlot", back_populates="shelf", cascade="all, delete-orphan")
