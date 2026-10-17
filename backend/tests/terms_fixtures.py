"""Explicit synthetic legal publication fixtures. Never imported by runtime code."""
from datetime import datetime, timezone
from unittest.mock import patch
from app.services.terms_document_service import TermsDocumentService, content_hash
from app.services.terms_acceptance_service import TermsAcceptanceService
from app.core.config import settings

TEST_CONTENT = "TEST FIXTURE ONLY — not approved legal terms.\n".encode("utf-8")
TEST_HASH = content_hash(TEST_CONTENT)

def publish_test_terms(db, version=None):
    registry = TermsDocumentService(db)
    current = registry.current()
    if current and (version is None or current.terms_version == version):
        return current
    draft = registry.create_draft(version=version or settings.PURCHASE_TERMS_VERSION,
        document_url="https://terms.invalid/test-fixture.txt", body=TEST_CONTENT,
        approver_identity="TEST FIXTURE ONLY", approval_reference="TEST FIXTURE ONLY",
        approval_timestamp=datetime(2026, 10, 17, tzinfo=timezone.utc))
    with patch("app.services.terms_document_service.fetch_document", return_value=TEST_CONTENT):
        return registry.approve(draft.id, expected_generation=registry.generation())

def accept_test_terms(db, user_id):
    document = publish_test_terms(db)
    with patch("app.services.terms_document_service.fetch_document", return_value=TEST_CONTENT):
        return TermsAcceptanceService(db).record(user_id, document.terms_version,
            displayed_content_hash=document.document_sha256, source="test_fixture")


def copy_verified_terms(source, destination):
    """Replay synthetic registry snapshots in lifecycle order, respecting DB guards."""
    from sqlalchemy import select, update
    from app.models.verified_terms import TermsDocument, TermsPolicyState, TermsConsentEvidence
    documents = [dict(row) for row in source.execute(select(TermsDocument.__table__)).mappings()]
    published = sorted((row for row in documents if row["status"] != "DRAFT"),
                       key=lambda row: (row["status"] == "APPROVED", row["approved_at"], str(row["id"])))
    for row in documents:
        destination.execute(TermsDocument.__table__.insert().values(**{
            **row, "status": "DRAFT", "approved_at": None, "superseded_at": None}))
    previous = None
    for generation, row in enumerate(published, 1):
        destination.execute(update(TermsPolicyState).values(current_document_id=row["id"], generation=generation))
        if previous is not None:
            destination.execute(update(TermsDocument).where(TermsDocument.id == previous["id"]).values(
                status="SUPERSEDED", superseded_at=previous["superseded_at"]))
        destination.execute(update(TermsDocument).where(TermsDocument.id == row["id"]).values(
            status="APPROVED", approved_at=row["approved_at"]))
        previous = row
    rows = [dict(row) for row in source.execute(select(TermsConsentEvidence.__table__)).mappings()]
    if rows:
        destination.execute(TermsConsentEvidence.__table__.insert(), rows)
