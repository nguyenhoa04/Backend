import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class QrAccessTokenStatus(str, enum.Enum):
    VALID = "valid"
    USED = "used"
    EXPIRED = "expired"
    REVOKED = "revoked"


class QrAccessToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "qr_access_tokens"

    user_id = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False)
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    status: Mapped[QrAccessTokenStatus] = mapped_column(
        Enum(
            QrAccessTokenStatus,
            name="qr_access_token_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=QrAccessTokenStatus.VALID,
        server_default=QrAccessTokenStatus.VALID.value,
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="qr_access_tokens")
    cabinet = relationship("Cabinet", back_populates="qr_access_tokens")
    shopping_session = relationship("ShoppingSession", back_populates="qr_access_token", uselist=False)

    @property
    def cabinet_code(self) -> str | None:
        return self.cabinet.cabinet_code if self.cabinet else None
