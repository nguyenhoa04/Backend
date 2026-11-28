"""Account-only publication and consent. No preview interaction writes evidence."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, inspect

from app.core.config import settings
from app.models.account_consent import AccountConsentEvent, AccountDocument, AccountPolicy
from app.services.terms_document_service import TermsConsentError, content_hash, fetch_document


def is_draft_labelled(body):
    """Recognize the original English and Vietnamese draft labels without rewriting content."""
    text = body.decode('utf-8').upper()
    return 'DRAFT' in text or 'DỰ THẢO' in text


def fail(code, message, status=409):
    raise TermsConsentError(code, message, status)


class AccountConsentService:
    def __init__(self, db):
        self.db = db

    def policy(self, *, lock=False):
        if lock and self.db.get_bind().dialect.name == 'sqlite':
            # Obtain SQLite's write reservation without updating a guarded policy row.
            connection = self.db.connection()
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql('BEGIN IMMEDIATE')
        stmt = select(AccountPolicy).where(AccountPolicy.id == 1).execution_options(populate_existing=True)
        if lock:
            stmt = stmt.with_for_update()
        policy = self.db.scalar(stmt)
        if policy is None:
            fail('ACCOUNT_POLICY_UNAVAILABLE', 'Account policy is unavailable.', 503)
        return policy

    def effective_policy(self, *, lock=False):
        # A published policy is mandatory even if rollout configuration is later
        # switched off. Unmigrated installations keep their existing behavior.
        if not inspect(self.db.connection()).has_table('account_policy'):
            if settings.REGISTRATION_CONSENT_ENABLED:
                fail('ACCOUNT_POLICY_UNAVAILABLE', 'Account consent schema is unavailable.', 503)
            return None
        policy = self.policy(lock=lock)
        if policy.generation == 0:
            if settings.REGISTRATION_CONSENT_ENABLED:
                fail('ACCOUNT_POLICY_UNAVAILABLE', 'Approved account terms and privacy policy must be activated first.', 503)
            return None
        return policy

    def documents(self, policy):
        return {purpose: self.db.get(AccountDocument, getattr(policy, purpose + '_id'), populate_existing=True)
                for purpose in ('terms', 'privacy', 'research') if getattr(policy, purpose + '_id') is not None}

    @staticmethod
    def verify(document):
        try:
            if (document.status != 'APPROVED' or is_draft_labelled(document.content_bytes)
                    or content_hash(document.content_bytes) != document.document_sha256):
                raise ValueError('Unapproved or altered content')
            if document.purpose == 'terms' and document.summary_bytes is None:
                raise ValueError('Missing approved registration summary')
            if document.summary_bytes is not None and (
                    is_draft_labelled(document.summary_bytes)
                    or content_hash(document.summary_bytes) != document.summary_sha256):
                raise ValueError('Altered summary')
        except (AttributeError, ValueError, UnicodeError, TypeError) as exc:
            raise TermsConsentError('ACCOUNT_CONTENT_UNAVAILABLE', 'Account document integrity check failed.', 503) from exc

    def prepare_registration(self, payload):
        policy = self.effective_policy(lock=True)
        if policy is None:
            if payload is not None:
                fail('ACCOUNT_CONSENT_INACTIVE', 'Preview choices are not legal acceptance.')
            return []
        if payload is None or payload.generation != policy.generation:
            fail('ACCOUNT_CONSENT_REQUIRED', 'Review the current account terms and privacy policy.')
        docs = self.documents(policy)
        events = []
        for purpose, action in (('terms', 'accepted'), ('privacy', 'acknowledged'), ('research', 'granted')):
            decision = getattr(payload, purpose)
            if purpose == 'research' and (decision is None or not decision.confirmed):
                continue  # Optional refusal never blocks account creation.
            document = docs.get(purpose)
            if document is None or decision is None or not decision.confirmed:
                fail('ACCOUNT_CONSENT_REQUIRED', 'Terms acceptance and Privacy Policy acknowledgment are required.')
            self.verify(document)
            if decision.version != document.version or decision.document_sha256 != document.document_sha256:
                fail('ACCOUNT_DOCUMENT_CHANGED', 'Document version or content changed; review it again.')
            events.append((document, action))
        return events

    def record(self, user_id, decisions):
        for document, action in decisions:
            self.db.add(AccountConsentEvent(user_id=user_id, document_id=document.id,
                purpose=document.purpose, version=document.version,
                document_sha256=document.document_sha256, displayed_content_hash=document.document_sha256,
                action=action))
        self.db.flush()  # Caller commits user, tokens and all decisions together.

    def withdraw_research(self, user_id):
        # Serialize decisions for this user (PostgreSQL) or database (SQLite).
        from app.models.user import User
        if self.db.get_bind().dialect.name == 'sqlite':
            connection = self.db.connection()
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql('BEGIN IMMEDIATE')
        self.db.scalar(select(User).where(User.id == user_id).with_for_update())
        latest = self.db.scalar(select(AccountConsentEvent).where(
            AccountConsentEvent.user_id == user_id, AccountConsentEvent.purpose == 'research')
            .order_by(AccountConsentEvent.sequence.desc()).limit(1))
        if latest is not None and latest.action == 'granted':
            document = self.db.get(AccountDocument, latest.document_id)
            self.record(user_id, [(document, 'withdrawn')])
        self.db.commit()
        return {'research_consent': False}

    def create_draft(self, *, purpose, version, body, document_url, summary=None):
        if purpose not in ('terms', 'privacy', 'research') or not version.strip() or len(version) > 64:
            raise ValueError('Invalid account document identity')
        from urllib.parse import urlsplit
        url = urlsplit(document_url)
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.fragment:
            raise ValueError('An immutable HTTPS document URL is required')
        document = AccountDocument(id=uuid4(), purpose=purpose, version=version,
            status='DRAFT', content_bytes=body, document_sha256=content_hash(body),
            document_url=document_url, summary_bytes=summary,
            summary_sha256=content_hash(summary) if summary is not None else None)
        self.db.add(document)
        self.db.flush()
        return document

    def activate(self, *, document_ids, expected_generation, approver_identity,
                 approval_reference, approval_timestamp):
        """Privileged offline operation, never exposed through HTTP or run by preview.

        Call only with actual approval, after separate review of documents and summary.
        Network verification finishes before the policy lock.
        """
        if not approver_identity.strip() or not approval_reference.strip() or approval_timestamp.tzinfo is None:
            raise ValueError('Actual approval evidence with a timezone-aware timestamp is required')
        if set(document_ids) not in ({'terms', 'privacy'}, {'terms', 'privacy', 'research'}):
            raise ValueError('Activate both mandatory documents together')
        def snapshot(doc):
            return (doc.id, doc.purpose, doc.version, doc.document_sha256,
                    content_hash(doc.content_bytes), doc.summary_sha256,
                    content_hash(doc.summary_bytes) if doc.summary_bytes else None,
                    doc.status, doc.document_url)

        snapshots = {}
        for purpose, document_id in document_ids.items():
            doc = self.db.get(AccountDocument, document_id)
            if doc is None or doc.purpose != purpose or doc.status not in ('DRAFT', 'APPROVED'):
                raise ValueError('Invalid activation document')
            if is_draft_labelled(doc.content_bytes) or (doc.summary_bytes and is_draft_labelled(doc.summary_bytes)):
                raise ValueError('Draft-labelled documents cannot become effective')
            if purpose == 'terms' and doc.summary_bytes is None:
                raise ValueError('An approved registration summary is required')
            if content_hash(doc.content_bytes) != doc.document_sha256 or content_hash(fetch_document(doc.document_url)) != doc.document_sha256:
                raise ValueError('Publication content failed SHA-256 verification')
            if doc.summary_bytes is not None and content_hash(doc.summary_bytes) != doc.summary_sha256:
                raise ValueError('Summary integrity failed')
            snapshots[purpose] = snapshot(doc)
        policy = self.policy(lock=True)
        if policy.generation != expected_generation:
            fail('ACCOUNT_POLICY_CHANGED', 'Policy changed during approval.')
        old_docs = self.documents(policy)
        approved_ids = set(document_ids.values())
        for purpose, expected in snapshots.items():
            doc = self.db.get(AccountDocument, expected[0], populate_existing=True, with_for_update=True)
            if snapshot(doc) != expected:
                fail('ACCOUNT_DOCUMENT_CHANGED', 'Document changed during publication.')
            if doc.status == 'DRAFT':
                doc.status = 'APPROVED'
                doc.approver_identity = approver_identity
                doc.approval_reference = approval_reference
                doc.approval_timestamp = approval_timestamp
                doc.approved_at = datetime.now(timezone.utc)
        self.db.flush()
        policy.terms_id = document_ids['terms']
        policy.privacy_id = document_ids['privacy']
        policy.research_id = document_ids.get('research')
        policy.generation += 1
        self.db.flush()
        for doc in old_docs.values():
            if doc.id not in approved_ids:
                doc.status = 'SUPERSEDED'
        self.db.commit()
