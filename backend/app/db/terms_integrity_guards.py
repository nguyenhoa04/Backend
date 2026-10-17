"""Database guards also used by explicit metadata-based disposable fixtures."""
ENCODING = 'utf8-plain-text-v1'
TABLES = ('terms_consent_evidence', 'terms_policy_state', 'terms_documents')
IMMUTABLE = ('id', 'terms_version', 'document_url', 'document_sha256', 'content_bytes',
             'content_encoding', 'approver_identity', 'approval_reference',
             'approval_timestamp', 'approved_at', 'created_at')


def install_guards(conn):
    pg = conn.dialect.name == 'postgresql'
    schema = (conn.get_execution_options().get("schema_translate_map") or {}).get(None)
    prefix = conn.dialect.identifier_preparer.quote_schema(schema) + "." if schema else ""
    names = {"terms_v1_"+name for name in ("document_immutable", "document_current", "document_no_approved_insert", "document_no_delete", "policy_monotonic", "policy_no_delete", "consent_no_update", "consent_no_delete")}
    if conn.dialect.name == 'sqlite':
        found = {row[0] for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='trigger'")}.intersection(names)
    else:
        found = {row[0] for row in conn.exec_driver_sql("SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE NOT t.tgisinternal AND n.nspname=COALESCE(%s,current_schema())", (schema,))}.intersection(names)
    if found == names:
        return
    if found:
        raise RuntimeError("Incomplete terms integrity guards; migrate/repair before use.")
    def trigger(name, table, event, condition, message):
        if pg:
            condition = condition.replace("FROM terms_policy_state", f"FROM {prefix}terms_policy_state")
            # Dollar quoting and all identifiers/messages are fixed integrity constants.
            conn.exec_driver_sql(f"""CREATE FUNCTION {prefix}{name}_fn() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN IF {condition} THEN RAISE EXCEPTION '{message}'; END IF;
                RETURN {'OLD' if event == 'DELETE' else 'NEW'}; END $$""")
            conn.exec_driver_sql(f'CREATE TRIGGER {name} BEFORE {event} ON {prefix}{table} FOR EACH ROW EXECUTE FUNCTION {prefix}{name}_fn()')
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


