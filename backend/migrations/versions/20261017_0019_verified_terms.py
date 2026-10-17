"""Verified terms registry and append-only consent evidence. No legal data seeded.

Revision ID: 20261017_0019
Revises: 20261016_0018
"""
from alembic import op
import sqlalchemy as sa

revision = "20261017_0019"
down_revision = "20261016_0018"
branch_labels = depends_on = None

ENCODING = 'utf8-plain-text-v1'
TABLES = ('terms_consent_evidence', 'terms_policy_state', 'terms_documents')
IMMUTABLE = ('id', 'terms_version', 'document_url', 'document_sha256', 'content_bytes',
             'content_encoding', 'approver_identity', 'approval_reference',
             'approval_timestamp', 'approved_at', 'created_at')


def upgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Verified terms migration requires an online disposable rehearsal before deployment.")
    op.create_table('terms_documents',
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
    op.create_index('uq_terms_v1_one_approved', 'terms_documents', ['status'], unique=True,
        sqlite_where=sa.text("status='APPROVED'"), postgresql_where=sa.text("status='APPROVED'"))
    op.create_table('terms_policy_state',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('generation', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('current_document_id', sa.Uuid()),
        sa.Column('current_status', sa.String(16), nullable=False, server_default='APPROVED'),
        sa.CheckConstraint('id=1', name='ck_terms_v1_singleton'),
        sa.CheckConstraint("current_status='APPROVED'", name='ck_terms_v1_current_status'),
        sa.CheckConstraint('(generation=0 AND current_document_id IS NULL) OR (generation>0 AND current_document_id IS NOT NULL)', name='ck_terms_v1_configured_state'),
        sa.ForeignKeyConstraint(['current_document_id', 'current_status'], ['terms_documents.id', 'terms_documents.status'],
            name='fk_terms_v1_current_approved', deferrable=True, initially='DEFERRED'))
    op.execute(sa.text('INSERT INTO terms_policy_state (id,generation) VALUES (1,0)'))
    op.create_table('terms_consent_evidence',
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
    op.create_index('ix_terms_v1_consent_user_time', 'terms_consent_evidence', ['user_id','accepted_at'])
    install_guards(op.get_bind())


def install_guards(conn):
    pg = conn.dialect.name == 'postgresql'
    def trigger(name, table, event, condition, message):
        if pg:
            # Dollar quoting and all identifiers/messages are fixed migration constants.
            conn.exec_driver_sql(f"""CREATE FUNCTION {name}_fn() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN IF {condition} THEN RAISE EXCEPTION '{message}'; END IF;
                RETURN {'OLD' if event == 'DELETE' else 'NEW'}; END $$""")
            conn.exec_driver_sql(f'CREATE TRIGGER {name} BEFORE {event} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}_fn()')
        else:
            conn.exec_driver_sql(f"CREATE TRIGGER {name} BEFORE {event} ON {table} WHEN {condition} BEGIN SELECT RAISE(ABORT, '{message}'); END")
    different = ' OR '.join(f'NEW.{column} IS {"DISTINCT FROM" if pg else "NOT"} OLD.{column}' for column in IMMUTABLE)
    pointer_diff = 'NEW.current_document_id IS ' + ('DISTINCT FROM' if pg else 'NOT') + ' OLD.current_document_id'
    trigger('terms_v1_document_immutable','terms_documents','UPDATE',
        f"(OLD.status != 'DRAFT' AND ({different})) OR (OLD.status='SUPERSEDED' AND (NEW.status!='SUPERSEDED' OR NEW.superseded_at IS {'DISTINCT FROM' if pg else 'NOT'} OLD.superseded_at)) OR (OLD.status='DRAFT' AND NEW.status='SUPERSEDED') OR (OLD.status='APPROVED' AND NEW.status NOT IN ('APPROVED','SUPERSEDED'))", 'published terms are immutable')
    trigger('terms_v1_document_current','terms_documents','UPDATE',
        "(NEW.status='APPROVED' AND NOT EXISTS (SELECT 1 FROM terms_policy_state WHERE id=1 AND current_document_id=NEW.id)) OR (NEW.status='SUPERSEDED' AND EXISTS (SELECT 1 FROM terms_policy_state WHERE id=1 AND current_document_id=NEW.id))", 'terms policy pointer mismatch')
    trigger('terms_v1_document_no_approved_insert','terms_documents','INSERT', "NEW.status!='DRAFT'", 'documents must begin as drafts')
    trigger('terms_v1_document_no_delete','terms_documents','DELETE', "OLD.status!='DRAFT'", 'published terms cannot be deleted')
    trigger('terms_v1_policy_monotonic','terms_policy_state','UPDATE',
        f"NEW.id!=OLD.id OR NEW.current_status!=OLD.current_status OR (({pointer_diff}) AND (NEW.current_document_id IS NULL OR NEW.generation!=OLD.generation+1)) OR (NOT ({pointer_diff}) AND NEW.generation!=OLD.generation)", 'terms generation must increase exactly once')
    trigger('terms_v1_policy_no_delete','terms_policy_state','DELETE', 'TRUE', 'policy history cannot be cleared')
    for event in ('UPDATE','DELETE'):
        trigger('terms_v1_consent_no_'+event.lower(), 'terms_consent_evidence', event, 'TRUE', 'consent evidence is append-only')


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Terms downgrade requires online history validation.")
    conn = op.get_bind()
    if conn.scalar(sa.text('SELECT count(*) FROM terms_documents')) or conn.scalar(sa.text('SELECT count(*) FROM terms_consent_evidence')):
        raise RuntimeError('Terms history exists; downgrade refused')
    names = ('document_immutable','document_current','document_no_approved_insert','document_no_delete',
             'policy_monotonic','policy_no_delete','consent_no_update','consent_no_delete')
    if conn.dialect.name == 'postgresql':
        # Drop only migration-owned empty schema/functions; never rewrite business rows.
        for table in TABLES:
            op.drop_table(table)
        for name in names:
            conn.exec_driver_sql(f'DROP FUNCTION terms_v1_{name}_fn()')
    else:
        for table in TABLES:
            op.drop_table(table)


