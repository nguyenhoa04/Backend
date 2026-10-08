from sqlalchemy import ForeignKey, JSON, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class SessionFinalization(TimestampMixin, Base):
    __tablename__ = "session_finalizations"
    session_id = mapped_column(Uuid, ForeignKey("shopping_sessions.id", ondelete="CASCADE"), primary_key=True)
    final_event_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    response_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
