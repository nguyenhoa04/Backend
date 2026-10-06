import enum
from typing import Optional

from sqlalchemy import Enum, ForeignKey, Index, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class DeviceEventType(str, enum.Enum):
    UNLOCK_SENT = "unlock_sent"
    UNLOCK_FAILED = "unlock_failed"
    DOOR_OPENED = "door_opened"
    DOOR_CLOSED = "door_closed"
    CART_READY = "cart_ready"
    DEVICE_ONLINE = "device_online"
    DEVICE_OFFLINE = "device_offline"
    PRODUCT_INTERACTION = "product_interaction"


class DeviceEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "device_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_device_events_event_id"),
        Index(
            "uq_device_events_cabinet_correlation",
            "cabinet_id",
            "correlation_id",
            unique=True,
        ),
    )

    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False)
    session_id = mapped_column(ForeignKey("shopping_sessions.id", ondelete="SET NULL"), nullable=True)
    device_type: Mapped[str] = mapped_column(String(50), nullable=False)
    device_code: Mapped[str] = mapped_column(String(100), nullable=False)
    event_type: Mapped[DeviceEventType] = mapped_column(
        Enum(
            DeviceEventType,
            name="device_event_type",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        nullable=False,
    )
    correlation_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    event_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    payload_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    cabinet = relationship("Cabinet")
    shopping_session = relationship("ShoppingSession", back_populates="device_events")
