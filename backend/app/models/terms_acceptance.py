from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TermsAcceptance(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "terms_acceptances"
    __table_args__ = (
        UniqueConstraint("user_id", "terms_version", name="uq_terms_acceptances_user_version"),
        CheckConstraint("length(trim(terms_version)) > 0 AND length(trim(acceptance_source)) > 0", name="ck_terms_acceptances_identity_nonempty"),
        CheckConstraint("document_sha256 IS NULL OR length(document_sha256) = 64", name="ck_terms_acceptances_document_hash_length"),
        Index("ix_terms_acceptances_user_accepted_at", "user_id", "accepted_at"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    terms_version: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    acceptance_source: Mapped[str] = mapped_column(String(32), nullable=False)
    document_sha256: Mapped[str | None] = mapped_column(String(64))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String(128))
