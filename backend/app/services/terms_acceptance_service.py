"""Verified append-only consent; legacy rows never become inferred evidence."""
from dataclasses import dataclass
import hmac
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select
from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError
from app.models.verified_terms import TermsConsentEvidence, TermsDocument, TermsPolicyState
from app.models.user import User
from app.services import terms_document_service as documents


@dataclass(frozen=True)
class VerifiedContent:
    document_id: UUID
    version: str
    digest: str


class TermsAcceptanceService:
    def __init__(self, db):
        self.db = db
        self.registry = documents.TermsDocumentService(db)

    def current_version(self):
        if settings.ACADEMIC_DEMO_MODE:
            from app.services.academic_demo_service import AcademicDemoService
            return AcademicDemoService(self.db).documents()['documents']['purchase']['version']
        document = self.registry.current()
        return document.terms_version if document else settings.PURCHASE_TERMS_VERSION

    def get_current(self, user_id):
        return self.db.scalar(select(TermsConsentEvidence).join(TermsDocument,
            TermsConsentEvidence.document_id == TermsDocument.id).join(TermsPolicyState,
            TermsPolicyState.current_document_id == TermsDocument.id).where(
                TermsPolicyState.id == 1, TermsDocument.status == "APPROVED",
                TermsConsentEvidence.user_id == user_id))

    def is_current_accepted(self, user_id):
        if settings.ACADEMIC_DEMO_MODE:
            from app.services.academic_demo_service import AcademicDemoService
            return AcademicDemoService(self.db).current_purchase(user_id) is not None
        return self.get_current(user_id) is not None

    def require_current(self, user_id):
        if settings.ACADEMIC_DEMO_MODE:
            from app.services.academic_demo_service import AcademicDemoService
            acceptance = AcademicDemoService(self.db).current_purchase(user_id)
        else:
            acceptance = self.get_current(user_id)
        if acceptance is None:
            raise ConflictError("Acceptance of the current approved purchase terms is required.")
        return acceptance

    def prepare(self, version, displayed_content_hash, *, request_id=None):
        document = self.registry.current()
        if document is None:
            raise documents.TermsConsentError("TERMS_NOT_APPROVED", "No approved purchase terms are available.")
        if version != document.terms_version:
            raise documents.TermsConsentError("TERMS_VERSION_STALE", "Accept the current approved terms version.")
        if not isinstance(displayed_content_hash, str) or not hmac.compare_digest(displayed_content_hash, document.document_sha256):
            documents.integrity_failure(document, "displayed_hash_mismatch", displayed_content_hash, request_id)
            raise documents.TermsConsentError("TERMS_CONTENT_MISMATCH", "Displayed content does not match the approved document.")
        observed = None
        try:
            if documents.content_hash(document.content_bytes) != document.document_sha256:
                raise ValueError("Stored content mismatch")
            observed = documents.content_hash(documents.fetch_document(document.document_url))
            if observed != document.document_sha256:
                raise ValueError("Hosted content mismatch")
        except (ValueError, UnicodeError, httpx.HTTPError, OSError) as exc:
            documents.integrity_failure(document, "content_verification_failed", observed, request_id)
            raise documents.TermsConsentError("TERMS_CONTENT_UNAVAILABLE", "Document content could not be verified. Please retry later.", 503) from exc
        return VerifiedContent(document.id, version, displayed_content_hash)

    def record(self, user_id, version, *, displayed_content_hash=None, source,
               ip_address=None, user_agent=None, request_id=None, commit=True, verified=None):
        if not isinstance(displayed_content_hash, str):
            raise documents.TermsConsentError("TERMS_CONTENT_HASH_REQUIRED", "The displayed content hash is required.", 422)
        document = self.registry.current()
        existing = self.get_current(user_id)
        if (existing is not None and document is not None and version == document.terms_version
                and displayed_content_hash == document.document_sha256):
            self.registry.lock_policy()
            current = self.registry.current()
            if current is None or current.id != document.id:
                raise documents.TermsConsentError("TERMS_VERSION_STALE", "Terms changed; load the current document.")
            if commit:
                self.db.commit()
            return existing
        proof = verified or self.prepare(version, displayed_content_hash, request_id=request_id)
        self.registry.lock_policy()
        document = self.registry.current()
        if (document is None or proof.document_id != document.id or proof.version != version
                or version != document.terms_version or proof.digest != displayed_content_hash
                or proof.digest != document.document_sha256):
            raise documents.TermsConsentError("TERMS_VERSION_STALE", "Terms changed during content verification.")
        if self.db.get(User, user_id) is None:
            raise NotFoundError("User not found.")
        acceptance = self.get_current(user_id)
        if acceptance is None:
            acceptance = TermsConsentEvidence(id=uuid4(), user_id=user_id, document_id=document.id,
                terms_version=version, document_url=document.document_url,
                document_sha256=document.document_sha256, displayed_content_hash=displayed_content_hash,
                acceptance_source=source, ip_address=ip_address,
                user_agent=user_agent[:512] if user_agent else None,
                request_id=request_id[:128] if request_id else None)
            self.db.add(acceptance)
            self.db.flush()
        if commit:
            self.db.commit()
            self.db.refresh(acceptance)
        return acceptance
