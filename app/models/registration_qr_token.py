import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class RegistrationQrTokenStatus(str, enum.Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class RegistrationQrToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "registration_qr_tokens"

    cabinet_id = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    status: Mapped[RegistrationQrTokenStatus] = mapped_column(
        Enum(
            RegistrationQrTokenStatus,
            name="registration_qr_token_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=RegistrationQrTokenStatus.ACTIVE,
        server_default=RegistrationQrTokenStatus.ACTIVE.value,
        nullable=False,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    cabinet = relationship("Cabinet", back_populates="registration_qr_tokens")

    @property
    def cabinet_code(self) -> str | None:
        return self.cabinet.cabinet_code if self.cabinet else None

    @property
    def cabinet_name(self) -> str | None:
        return self.cabinet.name if self.cabinet else None
