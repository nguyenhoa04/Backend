"""Operator-only account publication; requires actual approval of the complete bundle.

No defaults, automatic approval, HTTP approval endpoint or consent creation.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.account_consent import AccountDocument
from app.services.account_consent_service import AccountConsentService, is_draft_labelled
from app.services.terms_document_service import content_hash


def load_bundle(manifest_path):
    """Validate independently supplied approval hashes before opening a transaction.

    File paths are relative to the manifest. The Terms summary is part of approval.
    URLs are subsequently checked over HTTPS by the publication service.
    """
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict) or set(manifest) not in (
            {'terms', 'privacy'}, {'terms', 'privacy', 'research'}):
        raise ValueError('Provide separate terms and privacy entries; research is optional')
    bundle = {}
    for purpose, entry in manifest.items():
        required = {'file', 'version', 'url', 'sha256'}
        if purpose == 'terms':
            required |= {'summary_file', 'summary_sha256'}
        if not isinstance(entry, dict) or set(entry) != required:
            raise ValueError(f'Invalid {purpose} manifest fields: expected {sorted(required)}')
        body = (manifest_path.parent / entry['file']).read_bytes()
        summary = ((manifest_path.parent / entry['summary_file']).read_bytes()
                   if purpose == 'terms' else None)
        if content_hash(body) != entry['sha256']:
            raise ValueError(f'{purpose} file differs from the independently approved hash')
        if summary is not None and content_hash(summary) != entry['summary_sha256']:
            raise ValueError('Summary differs from the independently approved hash')
        if is_draft_labelled(body) or (summary is not None and is_draft_labelled(summary)):
            raise ValueError('Draft-labelled documents cannot become effective')
        bundle[purpose] = dict(purpose=purpose, version=entry['version'], body=body,
                               document_url=entry['url'], summary=summary)
    return bundle


def publish_bundle(db, bundle, *, expected_generation, approver_identity,
                   approval_reference, approval_timestamp):
    service = AccountConsentService(db)
    # One transaction: a failed HTTPS/hash/generation check leaves no new rows.
    documents = {}
    for purpose, entry in bundle.items():
        document = db.scalar(select(AccountDocument).where(
            AccountDocument.purpose == purpose, AccountDocument.version == entry['version']))
        if document is None:
            document = service.create_draft(**entry)
        elif (document.status not in ('DRAFT', 'APPROVED')
                or document.content_bytes != entry['body']
                or document.summary_bytes != entry['summary']
                or document.document_url != entry['document_url']
                or document.document_sha256 != content_hash(entry['body'])
                or document.summary_sha256 != (
                    content_hash(entry['summary']) if entry['summary'] is not None else None)):
            raise ValueError('Existing version differs or is superseded; supply a new reviewed version')
        documents[purpose] = document
    service.activate(document_ids={p: d.id for p, d in documents.items()},
                     expected_generation=expected_generation,
                     approver_identity=approver_identity, approval_reference=approval_reference,
                     approval_timestamp=approval_timestamp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--approver', required=True)
    parser.add_argument('--approval-reference', required=True)
    parser.add_argument('--approval-timestamp', type=datetime.fromisoformat, required=True)
    parser.add_argument('--expected-generation', type=int, required=True)
    args = parser.parse_args()
    if (not args.approver.strip() or not args.approval_reference.strip()
            or args.approval_timestamp.tzinfo is None or args.expected_generation < 0):
        parser.error('Actual approval identity, reference, timezone-aware time and generation are required')
    bundle = load_bundle(args.manifest)
    import app.db.base  # noqa: F401 - register the complete foreign-key graph
    with SessionLocal() as db:
        publish_bundle(db, bundle, expected_generation=args.expected_generation,
                       approver_identity=args.approver, approval_reference=args.approval_reference,
                       approval_timestamp=args.approval_timestamp)
    print(f'Published account bundle; generation={args.expected_generation + 1}')


if __name__ == '__main__':
    main()
