import enum

from sqlalchemy import Enum, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CabinetStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    MAINTENANCE = "maintenance"


class Cabinet(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cabinets"

    cabinet_code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    device_code: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, nullable=True)
    device_api_key_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[CabinetStatus] = mapped_column(
        Enum(
            CabinetStatus,
            name="cabinet_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=CabinetStatus.ACTIVE,
        server_default=CabinetStatus.ACTIVE.value,
        nullable=False,
    )

    qr_access_tokens = relationship("QrAccessToken", back_populates="cabinet")
    registration_qr_tokens = relationship("RegistrationQrToken", back_populates="cabinet")
    inventory_items = relationship("CabinetInventory", back_populates="cabinet")
    refill_logs = relationship("CabinetRefillLog", back_populates="cabinet")
    shopping_sessions = relationship("ShoppingSession", back_populates="cabinet")
    shelves = relationship("CabinetShelf", back_populates="cabinet", cascade="all, delete-orphan")
    inventory_movements = relationship("InventoryMovement", back_populates="cabinet")
