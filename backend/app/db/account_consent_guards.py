"""SQLite/PostgreSQL guards; shared by migrations and disposable test schemas."""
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
