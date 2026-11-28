"""Repository legal draft is review material, never approval or user evidence."""
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import settings
from app.models.verified_terms import TermsConsentEvidence, TermsDocument, TermsPolicyState
from app.services.terms_document_service import content_hash


DRAFT = Path(__file__).resolve().parents[2] / "docs/legal/purchase-and-debt-agreement-v1.0-draft.txt"


def test_purchase_draft_compatible_with_exact_byte_profile():
    body = DRAFT.read_bytes()
    assert "DRAFT — NOT EFFECTIVE" in body.decode("utf-8")
    assert len(content_hash(body)) == 64


def test_repository_draft_cannot_be_accepted_or_auto_published(
    client, db_session, user_factory, auth_headers_for_user, monkeypatch,
):
    # No legal draft is given synthetic approval, even in this isolated test.
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    digest = content_hash(DRAFT.read_bytes())
    monkeypatch.setattr(settings, "PURCHASE_TERMS_VERSION", "purchase-debt-v1.0-draft")
    monkeypatch.setattr(settings, "PURCHASE_TERMS_DOCUMENT_SHA256", digest)
    metadata = client.get("/api/v1/terms/current").json()
    assert metadata["acceptance_required_for_purchase"] is True
    assert metadata["approved_document"] is None
    assert metadata["document_url"] is None
    user = user_factory()
    response = client.post("/api/v1/terms/acceptance", headers=auth_headers_for_user(user), json={
        "terms_version": "purchase-debt-v1.0-draft", "displayed_content_hash": digest,
    })
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TERMS_NOT_APPROVED"
    assert db_session.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 0
    assert db_session.scalar(select(func.count()).select_from(TermsDocument)) == 0
    assert db_session.get(TermsPolicyState, 1).generation == 0
