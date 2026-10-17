"""Immutable publication registry. Configuration never creates approval."""
import hashlib
import logging
import json
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from sqlalchemy import select, update, func
from app.core.exceptions import ConflictError
from app.models.verified_terms import TermsDocument, TermsPolicyState

PROFILE = "utf8-plain-text-v1"
MAX_CONTENT_BYTES = 1048576
logger = logging.getLogger(__name__)


class TermsConsentError(ConflictError):
    def __init__(self, code, message, status_code=409):
        super().__init__(message)
        self.code, self.status_code = code, status_code


def content_hash(body: bytes) -> str:
    if (not body or len(body) > MAX_CONTENT_BYTES or body.startswith(b"\xef\xbb\xbf")
            or b"\r" in body or b"\0" in body):
        raise ValueError("Document must be nonempty UTF-8 plain text without BOM, CR or NUL.")
    decoded = body.decode("utf-8", errors="strict")
    if decoded.encode("utf-8") != body:
        raise ValueError("Document encoding changed.")
    return hashlib.sha256(body).hexdigest()


def fetch_document(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("An immutable HTTPS document URL is required.")
    with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
        with client.stream("GET", url, headers={"Accept": "text/plain", "Accept-Encoding": "identity"}) as response:
            response.raise_for_status()
            media = response.headers.get("content-type", "").lower().replace(" ", "")
            parameters = [part for part in media.split(";")[1:] if part.startswith("charset=")]
            if media.split(";")[0] != "text/plain" or any(part != "charset=utf-8" for part in parameters):
                raise ValueError("The approved document must be UTF-8 plain text.")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_CONTENT_BYTES:
                    raise ValueError("Document exceeds the content limit.")
    return bytes(body)


def integrity_failure(document, reason, observed=None, request_id=None):
    details = {"event": "TERMS_INTEGRITY_FAILURE", "reason": reason,
        "terms_version": document.terms_version, "document_id": str(document.id),
        "expected_hash": document.document_sha256, "observed_hash": observed,
        "request_id": request_id[:128] if request_id else None}
    # Keep structure in both LogRecord extras and ordinary application log output.
    logger.warning(json.dumps(details, sort_keys=True), extra=details)


class TermsDocumentService:
    def __init__(self, db):
        self.db = db

    def lock_policy(self, *, shared=False):
        if self.db.get_bind().dialect.name == "sqlite":
            self.db.execute(update(TermsPolicyState).where(TermsPolicyState.id == 1)
                .values(generation=TermsPolicyState.generation).execution_options(synchronize_session=False))
        return self.db.scalar(select(TermsPolicyState).where(TermsPolicyState.id == 1)
            .with_for_update(read=shared).execution_options(populate_existing=True))

    def snapshot(self):
        row = self.db.execute(select(TermsDocument, TermsPolicyState.generation)
            .select_from(TermsPolicyState).outerjoin(TermsDocument,
                (TermsPolicyState.current_document_id == TermsDocument.id) & (TermsDocument.status == "APPROVED"))
            .where(TermsPolicyState.id == 1).execution_options(populate_existing=True)).one()
        return row[0], row[1]

    def current(self):
        return self.snapshot()[0]

    def generation(self):
        return self.db.scalar(select(TermsPolicyState.generation).where(TermsPolicyState.id == 1)) or 0

    def create_draft(self, *, version, document_url, body, approver_identity,
                     approval_reference, approval_timestamp):
        if not version.strip() or len(version) > 64:
            raise ValueError("Provide a nonempty terms version of at most 64 characters.")
        if not approver_identity.strip() or not approval_reference.strip() or approval_timestamp.tzinfo is None:
            raise ValueError("Actual approval identity, reference and timezone-aware timestamp are required.")
        parsed = urlsplit(document_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Provide an immutable HTTPS document URL.")
        document = TermsDocument(id=uuid4(), terms_version=version, status="DRAFT",
            document_url=document_url, document_sha256=content_hash(body), content_bytes=body,
            content_encoding=PROFILE, approver_identity=approver_identity,
            approval_reference=approval_reference, approval_timestamp=approval_timestamp)
        self.db.add(document)
        self.db.flush()
        return document

    def approve(self, document_id, *, expected_generation, commit=True):
        candidate = self.db.get(TermsDocument, document_id)
        if candidate is None or candidate.status != "DRAFT":
            raise TermsConsentError("TERMS_NOT_DRAFT", "Only a draft document can be approved.")
        self.db.refresh(candidate)
        fields = ("terms_version", "document_url", "document_sha256", "content_bytes",
                  "approver_identity", "approval_reference", "approval_timestamp")
        expected = tuple(getattr(candidate, field) for field in fields)
        try:
            if (not candidate.approver_identity or not candidate.approval_reference or not candidate.approval_timestamp
                    or content_hash(candidate.content_bytes) != candidate.document_sha256
                    or content_hash(fetch_document(candidate.document_url)) != candidate.document_sha256):
                raise ValueError("Unverified approval content/evidence")
        except (ValueError, UnicodeError, httpx.HTTPError, OSError) as exc:
            integrity_failure(candidate, "publication_verification_failed")
            raise TermsConsentError("TERMS_CONTENT_UNAVAILABLE", "Approved document content could not be verified.", 503) from exc
        policy = self.lock_policy()
        if policy is None or policy.generation != expected_generation:
            raise TermsConsentError("TERMS_GENERATION_STALE", "Terms changed; review publication again.")
        self.db.refresh(candidate, with_for_update=True)
        if candidate.status != "DRAFT" or tuple(getattr(candidate, field) for field in fields) != expected:
            raise TermsConsentError("TERMS_DRAFT_CHANGED", "Draft changed during content verification.")
        old_id = policy.current_document_id
        self.db.execute(update(TermsPolicyState).where(TermsPolicyState.id == 1).values(
            current_document_id=candidate.id, generation=expected_generation + 1))
        if old_id is not None:
            self.db.execute(update(TermsDocument).where(TermsDocument.id == old_id).values(
                status="SUPERSEDED", superseded_at=func.now()))
        self.db.execute(update(TermsDocument).where(TermsDocument.id == candidate.id).values(
            status="APPROVED", approved_at=func.now()))
        self.db.flush()
        if commit:
            self.db.commit()
            self.db.refresh(candidate)
        # Return this immutable publication, even if a later publisher already superseded it.
        return candidate
