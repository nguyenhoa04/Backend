"""Account legal documents and append-only decisions, separate from purchase terms."""
import sqlalchemy as sa
from app.models.base import Base

metadata = Base.metadata
account_documents = sa.Table(
    "account_documents", metadata,
    sa.Column("id", sa.Uuid(), primary_key=True),
    sa.Column("purpose", sa.String(16), nullable=False),
    sa.Column("version", sa.String(64), nullable=False),
    sa.Column("status", sa.String(16), nullable=False, server_default="DRAFT"),
    sa.Column("content_bytes", sa.LargeBinary(), nullable=False),
    sa.Column("document_sha256", sa.String(64), nullable=False),
    sa.Column("summary_bytes", sa.LargeBinary()),
    sa.Column("summary_sha256", sa.String(64)),
    sa.Column("document_url", sa.Text(), nullable=False),
    sa.Column("approver_identity", sa.Text()),
    sa.Column("approval_reference", sa.Text()),
    sa.Column("approval_timestamp", sa.DateTime(timezone=True)),
    sa.Column("approved_at", sa.DateTime(timezone=True)),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint("purpose", "version"),
    sa.UniqueConstraint("id", "purpose", "version", "document_sha256"),
    sa.CheckConstraint("purpose IN ('terms','privacy','research')"),
    sa.CheckConstraint("status IN ('DRAFT','APPROVED','SUPERSEDED')"),
    sa.CheckConstraint("length(trim(version)) BETWEEN 1 AND 64 AND length(document_sha256)=64"),
    sa.CheckConstraint("(summary_bytes IS NULL AND summary_sha256 IS NULL) OR (summary_bytes IS NOT NULL AND length(summary_sha256)=64)"),
    sa.CheckConstraint("status='DRAFT' OR (document_url LIKE 'https://%' AND length(trim(approver_identity))>0 AND approver_identity IS NOT NULL AND length(trim(approval_reference))>0 AND approval_reference IS NOT NULL AND approval_timestamp IS NOT NULL AND approved_at IS NOT NULL)"),
)
account_policy = sa.Table(
    "account_policy", metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    sa.Column("generation", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("terms_id", sa.Uuid(), sa.ForeignKey("account_documents.id", ondelete="RESTRICT")),
    sa.Column("privacy_id", sa.Uuid(), sa.ForeignKey("account_documents.id", ondelete="RESTRICT")),
    sa.Column("research_id", sa.Uuid(), sa.ForeignKey("account_documents.id", ondelete="RESTRICT")),
    sa.CheckConstraint("id=1"),
    sa.CheckConstraint("(generation=0 AND terms_id IS NULL AND privacy_id IS NULL AND research_id IS NULL) OR (generation>0 AND terms_id IS NOT NULL AND privacy_id IS NOT NULL)"),
)
account_consent_events = sa.Table(
    "account_consent_events", metadata,
    sa.Column("sequence", sa.Integer(), primary_key=True, autoincrement=True),
    sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("document_id", sa.Uuid(), nullable=False),
    sa.Column("purpose", sa.String(16), nullable=False),
    sa.Column("version", sa.String(64), nullable=False),
    sa.Column("document_sha256", sa.String(64), nullable=False),
    sa.Column("displayed_content_hash", sa.String(64), nullable=False),
    sa.Column("action", sa.String(16), nullable=False),
    sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.ForeignKeyConstraint(["document_id", "purpose", "version", "document_sha256"],
        ["account_documents.id", "account_documents.purpose", "account_documents.version", "account_documents.document_sha256"], ondelete="RESTRICT"),
    sa.CheckConstraint("displayed_content_hash=document_sha256"),
    sa.CheckConstraint("(purpose='terms' AND action='accepted') OR (purpose='privacy' AND action='acknowledged') OR (purpose='research' AND action IN ('granted','withdrawn'))"),
)
sa.Index("ix_account_consent_user_sequence", account_consent_events.c.user_id, account_consent_events.c.sequence)

class AccountDocument(Base):
    __table__ = account_documents

class AccountPolicy(Base):
    __table__ = account_policy

class AccountConsentEvent(Base):
    __table__ = account_consent_events

@sa.event.listens_for(account_policy, "after_create")
def seed_policy(target, connection, **kwargs):
    connection.execute(target.insert().values(id=1, generation=0))

@sa.event.listens_for(metadata, "after_create")
def install_account_guards(target, connection, tables, **kwargs):
    if {"account_documents", "account_policy", "account_consent_events"}.issubset({t.name for t in tables}):
        from app.db.account_consent_guards import install_guards
        install_guards(connection)
