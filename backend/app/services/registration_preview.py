"""Pinned local drafts: read-only and unavailable unless preview is explicitly enabled."""
import json
from app.core.config import REPOSITORY_ROOT
from app.services.terms_document_service import content_hash
from app.services.account_consent_service import is_draft_labelled

LEGAL_DIR = REPOSITORY_ROOT / 'docs' / 'legal'

def draft_preview():
    manifest = json.loads((LEGAL_DIR / 'draft-manifest.json').read_text())
    documents = {}
    for purpose, name, version in (
        ('terms', 'terms-of-use-v1.1-draft.md', '1.1-draft'),
        ('summary', 'terms-registration-summary-v1.1-draft.md', '1.1-draft'),
        ('privacy', 'privacy-policy-v1.0-draft.md', '1.0-draft'),
    ):
        body = (LEGAL_DIR / name).read_bytes()
        if content_hash(body) != manifest[name] or not is_draft_labelled(body):
            raise ValueError('Draft manifest mismatch')
        documents[purpose] = {
            'status': 'DRAFT', 'version': version, 'document_sha256': manifest[name], 'content': body.decode('utf-8')}
    return {'mode': 'draft', 'label': 'DRAFT — NOT EFFECTIVE', 'generation': 0,
            'documents': documents, 'registration_required': False}
