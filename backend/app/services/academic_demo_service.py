"""Local, virtual-only demo. No publication, approval, or official consent writes."""
import hashlib
import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import inspect, select, text
from app.core.config import settings, REPOSITORY_ROOT
from app.models.academic_demo import AcademicDemoEnvironment, AcademicDemoAcknowledgement
from app.services.terms_document_service import TermsConsentError, content_hash

DOCUMENT_ROOT = REPOSITORY_ROOT / "docs/legal/review-2026-10-21/academic-demo-2026-10-22"
MANIFEST_HASH = "e900c8d7239faa74d7b95cf859c2a3229730594b08ed43e441fcb2ca2db1433c"
REQUIRED = ("terms", "privacy", "purchase")


def fail(message="Academic demo is unavailable in this environment.", code="ACADEMIC_DEMO_UNAVAILABLE"):
    raise TermsConsentError(code, message, 503)


def isolated_path(value):
    path = Path(value)
    resolved = path.resolve()
    if (not path.is_absolute() or str(path) != str(resolved) or resolved.name != "runtime.db"
            or resolved.parent.parent != Path("/private/tmp")
            or not resolved.parent.name.startswith("grab-and-go-academic-demo-")):
        fail("Academic demo requires a dedicated /private/tmp/grab-and-go-academic-demo-*/runtime.db.")
    if resolved.exists() and resolved.stat().st_nlink != 1:
        fail("Academic database must not be a hard link.")
    return resolved


def demo_documents():
    try:
        raw = (DOCUMENT_ROOT / "review-manifest.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != MANIFEST_HASH:
            raise ValueError("Manifest mismatch")
        manifest = json.loads(raw)
        result = {}
        for purpose, entry in manifest["documents"].items():
            path = DOCUMENT_ROOT / entry["file"]
            if path.resolve().parent != DOCUMENT_ROOT.resolve():
                raise ValueError("Invalid document path")
            body = path.read_bytes()
            if content_hash(body) != entry["sha256"]:
                raise ValueError("Document mismatch")
            result[purpose] = {"status": "DRAFT", "version": entry["version"],
                               "document_sha256": entry["sha256"], "content": body.decode("utf-8")}
        return result
    except (OSError, ValueError, KeyError, UnicodeError) as exc:
        raise TermsConsentError("ACADEMIC_DEMO_DOCUMENT_INVALID", "Demo document integrity verification failed.", 503) from exc


def validate_runtime(db):
    has_marker = inspect(db.get_bind()).has_table("academic_demo_environment")
    marker = db.get(AcademicDemoEnvironment, 1) if has_marker else None
    if not settings.ACADEMIC_DEMO_MODE:
        if marker is not None:
            fail("A demo database cannot be used outside academic demo mode.")
        return None
    if (settings.RUNTIME_ENVIRONMENT != "local_academic" or settings.AUTO_CREATE_TABLES
            or settings.DEBT_PROCESSING_JOB_ENABLED or settings.MIN_WALLET_BALANCE_TO_UNLOCK != 10000
            or settings.REGISTRATION_CONSENT_ENABLED or settings.REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED):
        fail("Invalid academic demo runtime flags; official consent/preview must remain separate.")
    if db.get_bind().dialect.name != "sqlite":
        fail()
    actual = db.execute(text("PRAGMA database_list")).all()
    filename = next((row[2] for row in actual if row[1] == "main"), "")
    path = isolated_path(filename)
    from sqlalchemy.engine import make_url
    configured = make_url(settings.DATABASE_URL)
    if configured.drivername != "sqlite" or isolated_path(configured.database or "") != path:
        fail("Configured and connected database differ.")
    try:
        instance = UUID(settings.ACADEMIC_DEMO_INSTANCE_ID or "")
    except ValueError:
        fail("Missing academic demo instance identifier.")
    if marker is None or marker.instance_id != instance or marker.database_path != str(path):
        fail("This database was not prepared for this academic demo instance.")
    # Never use a database with official publication/evidence as a demo bypass.
    for table in ("account_documents", "account_consent_events", "terms_documents", "terms_consent_evidence", "terms_acceptances"):
        if db.scalar(text(f"SELECT count(*) FROM {table}")):
            fail("Official documents or consent history exist; use a fresh isolated demo seed.")
    return marker


class AcademicDemoService:
    def __init__(self, db):
        self.db = db

    def documents(self):
        marker = validate_runtime(self.db)
        if marker is None:
            fail()
        return {"mode": "demo", "generation": 0, "instance_id": str(marker.instance_id),
                "registration_required": True, "legal_consent": False, "documents": demo_documents()}

    def prepare(self, payload):
        marker = validate_runtime(self.db)
        if marker is None:
            if payload is not None:
                raise TermsConsentError("ACADEMIC_DEMO_DISABLED", "Demo acknowledgements are not accepted in official mode.", 409)
            return None
        if payload is None or payload.instance_id != marker.instance_id:
            raise TermsConsentError("DEMO_ACKNOWLEDGEMENTS_REQUIRED", "Read and acknowledge the current demo documents.", 422)
        docs = demo_documents()
        for purpose in REQUIRED:
            choice, doc = getattr(payload, purpose), docs[purpose]
            if not choice.confirmed or choice.version != doc["version"] or choice.document_sha256 != doc["document_sha256"]:
                raise TermsConsentError("DEMO_DOCUMENT_STALE", "Demo documents changed or have not been acknowledged.", 409)
        return marker, docs, payload.research_optional

    def record(self, user_id, prepared):
        if prepared is None:
            return
        marker, docs, research = prepared
        # Re-verify the immutable local bundle immediately before the atomic write.
        if docs != demo_documents() or validate_runtime(self.db).instance_id != marker.instance_id:
            fail()
        for purpose in (*REQUIRED, *(("research_preference",) if research else ())):
            doc = docs["privacy" if purpose == "research_preference" else purpose]
            action = "demo_opt_in" if purpose == "research_preference" else "demo_acknowledged"
            exists = self.db.scalar(select(AcademicDemoAcknowledgement).where(
                AcademicDemoAcknowledgement.user_id == user_id, AcademicDemoAcknowledgement.purpose == purpose,
                AcademicDemoAcknowledgement.version == doc["version"], AcademicDemoAcknowledgement.document_sha256 == doc["document_sha256"],
                AcademicDemoAcknowledgement.action == action))
            if exists is None:
                self.db.add(AcademicDemoAcknowledgement(instance_id=marker.instance_id, user_id=user_id,
                    purpose=purpose, version=doc["version"], document_sha256=doc["document_sha256"], action=action))
        self.db.flush()

    def current_purchase(self, user_id):
        marker = validate_runtime(self.db)
        if marker is None:
            return None
        docs = demo_documents()
        purchase = None
        for purpose in REQUIRED:
            doc = docs[purpose]
            row = self.db.scalar(select(AcademicDemoAcknowledgement).where(
                AcademicDemoAcknowledgement.instance_id == marker.instance_id,
                AcademicDemoAcknowledgement.user_id == user_id, AcademicDemoAcknowledgement.purpose == purpose,
                AcademicDemoAcknowledgement.version == doc["version"], AcademicDemoAcknowledgement.document_sha256 == doc["document_sha256"],
                AcademicDemoAcknowledgement.action == "demo_acknowledged"))
            if row is None:
                return None
            if purpose == "purchase":
                purchase = row
        return purchase

    def withdraw_research_preference(self, user_id):
        marker = validate_runtime(self.db)
        if marker is None:
            fail()
        granted = self.db.scalars(select(AcademicDemoAcknowledgement).where(
            AcademicDemoAcknowledgement.user_id == user_id,
            AcademicDemoAcknowledgement.purpose == 'research_preference',
            AcademicDemoAcknowledgement.action == 'demo_opt_in')).all()
        for row in granted:
            withdrawn = self.db.scalar(select(AcademicDemoAcknowledgement).where(
                AcademicDemoAcknowledgement.user_id == user_id,
                AcademicDemoAcknowledgement.purpose == 'research_preference',
                AcademicDemoAcknowledgement.version == row.version,
                AcademicDemoAcknowledgement.document_sha256 == row.document_sha256,
                AcademicDemoAcknowledgement.action == 'demo_withdrawn'))
            if withdrawn is None:
                self.db.add(AcademicDemoAcknowledgement(instance_id=marker.instance_id, user_id=user_id,
                    purpose='research_preference', version=row.version,
                    document_sha256=row.document_sha256, action='demo_withdrawn'))
        self.db.flush()
