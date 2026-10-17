"""Immutable approved document registry; empty until actual legal publication."""
import sqlalchemy as sa
from app.models.base import Base

ENCODING = 'utf8-plain-text-v1'
TABLES = ('terms_consent_evidence', 'terms_policy_state', 'terms_documents')
IMMUTABLE = ('id', 'terms_version', 'document_url', 'document_sha256', 'content_bytes',
             'content_encoding', 'approver_identity', 'approval_reference',
             'approval_timestamp', 'approved_at', 'created_at')


terms_documents = sa.Table('terms_documents', Base.metadata,
    sa.Column('id', sa.Uuid(), primary_key=True),
    sa.Column('terms_version', sa.String(64), nullable=False, unique=True),
    sa.Column('status', sa.String(16), nullable=False, server_default='DRAFT'),
    sa.Column('document_url', sa.Text()),
    sa.Column('document_sha256', sa.String(64)),
    sa.Column('content_bytes', sa.LargeBinary()),
    sa.Column('content_encoding', sa.String(32), nullable=False, server_default=ENCODING),
    sa.Column('approver_identity', sa.Text()),
    sa.Column('approval_reference', sa.Text()),
    sa.Column('approval_timestamp', sa.DateTime(timezone=True)),
    sa.Column('approved_at', sa.DateTime(timezone=True)),
    sa.Column('superseded_at', sa.DateTime(timezone=True)),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint('id', 'status', name='uq_terms_v1_document_state'),
    sa.UniqueConstraint('id', 'terms_version', 'document_url', 'document_sha256', name='uq_terms_v1_document_snapshot'),
    sa.CheckConstraint("status IN ('DRAFT','APPROVED','SUPERSEDED')", name='ck_terms_v1_lifecycle'),
    sa.CheckConstraint("length(trim(terms_version)) BETWEEN 1 AND 64", name='ck_terms_v1_version'),
    sa.CheckConstraint("content_encoding = 'utf8-plain-text-v1'", name='ck_terms_v1_encoding'),
    sa.CheckConstraint("status = 'DRAFT' OR (document_url IS NOT NULL AND document_url LIKE 'https://%' AND document_sha256 IS NOT NULL AND length(document_sha256)=64 AND content_bytes IS NOT NULL AND approver_identity IS NOT NULL AND length(trim(approver_identity))>0 AND approval_reference IS NOT NULL AND length(trim(approval_reference))>0 AND approval_timestamp IS NOT NULL AND approved_at IS NOT NULL)", name='ck_terms_v1_publication_evidence'),
    sa.CheckConstraint("(status = 'SUPERSEDED' AND superseded_at IS NOT NULL) OR (status != 'SUPERSEDED' AND superseded_at IS NULL)", name='ck_terms_v1_superseded_audit'))
sa.Index('uq_terms_v1_one_approved', terms_documents.c.status, unique=True,
    sqlite_where=sa.text("status='APPROVED'"), postgresql_where=sa.text("status='APPROVED'"))
terms_policy_state = sa.Table('terms_policy_state', Base.metadata,
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('generation', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('current_document_id', sa.Uuid()),
    sa.Column('current_status', sa.String(16), nullable=False, server_default='APPROVED'),
    sa.CheckConstraint('id=1', name='ck_terms_v1_singleton'),
    sa.CheckConstraint("current_status='APPROVED'", name='ck_terms_v1_current_status'),
    sa.CheckConstraint('(generation=0 AND current_document_id IS NULL) OR (generation>0 AND current_document_id IS NOT NULL)', name='ck_terms_v1_configured_state'),
    sa.ForeignKeyConstraint(['current_document_id', 'current_status'], ['terms_documents.id', 'terms_documents.status'],
        name='fk_terms_v1_current_approved', deferrable=True, initially='DEFERRED'))

terms_consent_evidence = sa.Table('terms_consent_evidence', Base.metadata,
    sa.Column('id', sa.Uuid(), primary_key=True),
    sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('terms_version', sa.String(64), nullable=False),
    sa.Column('document_url', sa.Text(), nullable=False),
    sa.Column('document_sha256', sa.String(64), nullable=False),
    sa.Column('displayed_content_hash', sa.String(64), nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column('acceptance_source', sa.String(32), nullable=False),
    sa.Column('ip_address', sa.String(45)), sa.Column('user_agent', sa.Text()),
    sa.Column('request_id', sa.String(128)),
    sa.UniqueConstraint('user_id', 'document_id', name='uq_terms_v1_verified_consent'),
    sa.CheckConstraint('length(document_sha256)=64 AND displayed_content_hash=document_sha256', name='ck_terms_v1_displayed_hash'),
    sa.ForeignKeyConstraint(['document_id','terms_version','document_url','document_sha256'],
        ['terms_documents.id','terms_documents.terms_version','terms_documents.document_url','terms_documents.document_sha256'],
        ondelete='RESTRICT', name='fk_terms_v1_snapshot'))
sa.Index('ix_terms_v1_consent_user_time', terms_consent_evidence.c.user_id, terms_consent_evidence.c.accepted_at)



class TermsDocument(Base):
    __table__ = terms_documents

class TermsPolicyState(Base):
    __table__ = terms_policy_state

class TermsConsentEvidence(Base):
    __table__ = terms_consent_evidence

@sa.event.listens_for(terms_policy_state, "after_create")
def seed_unconfigured_policy(target, connection, **kwargs):
    connection.execute(target.insert().values(id=1, generation=0))

@sa.event.listens_for(Base.metadata, "after_create")
def create_integrity_guards(target, connection, tables, **kwargs):
    if {"terms_documents", "terms_policy_state", "terms_consent_evidence"}.issubset({table.name for table in tables}):
        from app.db.terms_integrity_guards import install_guards
        install_guards(connection)
