"""Separate account consent; no legal documents or approval seeded.

Revision ID: 20261019_0020
Revises: 20261017_0019
"""
from alembic import op
import sqlalchemy as sa

revision = '20261019_0020'
down_revision = '20261017_0019'
branch_labels = depends_on = None

# Frozen schema snapshot: future ORM edits must not change this migration.
metadata = sa.MetaData()
sa.Table('users', metadata, sa.Column('id', sa.Uuid(), primary_key=True))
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


def upgrade():
    if op.get_context().as_sql:
        raise RuntimeError('Account consent migration requires a disposable online rehearsal.')
    connection = op.get_bind()
    for table in (account_documents, account_policy, account_consent_events):
        table.create(connection)
    connection.execute(account_policy.insert().values(id=1, generation=0))
    install_guards(connection)

def downgrade():
    connection = op.get_bind()
    if op.get_context().as_sql:
        raise RuntimeError('Account consent downgrade requires online history validation.')
    if connection.scalar(sa.text('SELECT count(*) FROM account_documents')) or connection.scalar(sa.text('SELECT count(*) FROM account_consent_events')):
        raise RuntimeError('Account legal history exists; downgrade refused.')
    for name in ('account_consent_events', 'account_policy', 'account_documents'):
        op.drop_table(name)
    if connection.dialect.name == 'postgresql':
        for name in ('document_insert', 'document_update', 'document_delete', 'policy_update', 'policy_delete', 'event_insert', 'event_update', 'event_delete'):
            connection.exec_driver_sql(f'DROP FUNCTION account_v1_{name}_fn()')


def install_guards(conn):
    pg = conn.dialect.name == "postgresql"
    schema = (conn.get_execution_options().get("schema_translate_map") or {}).get(None)
    prefix = conn.dialect.identifier_preparer.quote_schema(schema) + "." if schema else ""

    def trigger(name, table, event, condition, message):
        name = "account_v1_" + name
        if pg:
            condition = condition.replace("FROM account_documents", f"FROM {prefix}account_documents").replace("FROM account_policy", f"FROM {prefix}account_policy")
            conn.exec_driver_sql(f"""CREATE FUNCTION {prefix}{name}_fn() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN IF {condition} THEN RAISE EXCEPTION '{message}'; END IF;
                RETURN {'OLD' if event == 'DELETE' else 'NEW'}; END $$""")
            conn.exec_driver_sql(f"CREATE TRIGGER {name} BEFORE {event} ON {prefix}{table} FOR EACH ROW EXECUTE FUNCTION {prefix}{name}_fn()")
        else:
            conn.exec_driver_sql(f"CREATE TRIGGER {name} BEFORE {event} ON {table} WHEN {condition} BEGIN SELECT RAISE(ABORT, '{message}'); END")

    trigger("document_insert", "account_documents", "INSERT", "NEW.status!='DRAFT'", "documents must begin as drafts")
    # Only retirement may change an approved document; every other byte is immutable.
    columns = ("id", "purpose", "version", "content_bytes", "document_sha256", "summary_bytes", "summary_sha256", "document_url", "approver_identity", "approval_reference", "approval_timestamp", "approved_at", "created_at")
    diff = " OR ".join(f"NEW.{c} IS {'DISTINCT FROM' if pg else 'NOT'} OLD.{c}" for c in columns)
    trigger("document_update", "account_documents", "UPDATE",
        f"(OLD.status!='DRAFT' AND ({diff})) OR (OLD.status='APPROVED' AND NEW.status NOT IN ('APPROVED','SUPERSEDED')) OR (OLD.status='SUPERSEDED' AND NEW.status!='SUPERSEDED') OR (OLD.status='DRAFT' AND NEW.status='SUPERSEDED')", "published account documents are immutable")
    trigger("document_delete", "account_documents", "DELETE", "OLD.status!='DRAFT'", "account documents cannot be deleted")
    trigger("policy_update", "account_policy", "UPDATE",
        "NEW.id!=OLD.id OR NEW.generation!=OLD.generation+1 OR NOT EXISTS (SELECT 1 FROM account_documents WHERE id=NEW.terms_id AND purpose='terms' AND status='APPROVED') OR NOT EXISTS (SELECT 1 FROM account_documents WHERE id=NEW.privacy_id AND purpose='privacy' AND status='APPROVED') OR (NEW.research_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM account_documents WHERE id=NEW.research_id AND purpose='research' AND status='APPROVED'))", "account policy requires approved purposes and increasing generation")
    trigger("policy_delete", "account_policy", "DELETE", "TRUE", "account policy cannot be deleted")
    trigger("event_insert", "account_consent_events", "INSERT",
        "NOT EXISTS (SELECT 1 FROM account_documents WHERE id=NEW.document_id AND status IN ('APPROVED','SUPERSEDED')) OR (NEW.action!='withdrawn' AND NOT EXISTS (SELECT 1 FROM account_policy WHERE (NEW.purpose='terms' AND terms_id=NEW.document_id) OR (NEW.purpose='privacy' AND privacy_id=NEW.document_id) OR (NEW.purpose='research' AND research_id=NEW.document_id)))", "draft or stale account consent is forbidden")
    for event in ("UPDATE", "DELETE"):
        trigger("event_" + event.lower(), "account_consent_events", event, "TRUE", "account consent history is append-only")
