"""Operator-only publication workflow. Requires real legal approval; never auto-seeds.

Run with --help. This command intentionally has no default legal inputs.
"""
import argparse
from datetime import datetime
from pathlib import Path
from app.db.session import SessionLocal
from app.services.terms_document_service import TermsDocumentService, content_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--sha256", required=True, help="Independently verified legally approved SHA-256")
    parser.add_argument("--approver", required=True)
    parser.add_argument("--approval-reference", required=True)
    parser.add_argument("--approval-timestamp", required=True, type=datetime.fromisoformat)
    parser.add_argument("--expected-generation", required=True, type=int)
    args = parser.parse_args()
    body = args.file.read_bytes()
    if content_hash(body) != args.sha256:
        parser.error("File hash differs from the supplied approval hash")
    # Register the complete FK/relationship graph in a standalone operator process.
    import app.db.base  # noqa: F401
    with SessionLocal() as db:
        service = TermsDocumentService(db)
        draft = service.create_draft(version=args.version, document_url=args.url, body=body,
            approver_identity=args.approver, approval_reference=args.approval_reference,
            approval_timestamp=args.approval_timestamp)
        # No intermediate commit: verification/generation failures roll back the entire publication.
        approved = service.approve(draft.id, expected_generation=args.expected_generation)
        print(f"Published {approved.terms_version}; generation={args.expected_generation + 1}; id={approved.id}")


if __name__ == "__main__":
    main()
