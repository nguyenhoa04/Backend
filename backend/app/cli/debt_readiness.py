"""Read-only configuration gate. Never enables features or connects to a DB.

An operator-provided approval reference records who approved the supplied terms;
this utility verifies the configured content hash, not legal sufficiency.
"""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import settings


def assess_configuration(config, *, approved_content=None, approval_reference=None, workers=1):
    blockers = []
    if config.DEBUG:
        blockers.append("DEBUG must be false before production activation.")
    if workers != 1:
        blockers.append("WebSocket fan-out currently requires exactly one API worker/instance.")
    if config.AUTO_CREATE_TABLES:
        blockers.append("AUTO_CREATE_TABLES must be false; use reviewed Alembic migrations.")
    if not config.AUTO_PAY_ON_FINALIZE:
        blockers.append("AUTO_PAY_ON_FINALIZE is required for automatic partial settlement.")
    if config.ALLOW_LEGACY_SHARED_DEVICE_KEY:
        blockers.append("Disable legacy shared device authentication before production activation.")
    if config.SECRET_KEY in {"", "development-only-change-me", "change-me-in-production", "replace-with-a-long-random-string"}:
        blockers.append("Replace the known development SECRET_KEY.")
    if not config.PURCHASE_TERMS_VERSION.strip():
        blockers.append("Configure the approved purchase terms version.")
    url = urlparse(config.PURCHASE_TERMS_DOCUMENT_URL or "")
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        blockers.append("Configure a public HTTPS URL for the approved terms content.")
    if not config.PURCHASE_TERMS_DOCUMENT_SHA256:
        blockers.append("Configure the approved terms SHA-256.")
    if not approval_reference or not approval_reference.strip():
        blockers.append("An operator-supplied terms approval reference is required.")
    if approved_content is None:
        blockers.append("Supply the approved terms content file for hash verification.")
    elif hashlib.sha256(approved_content).hexdigest().lower() != (config.PURCHASE_TERMS_DOCUMENT_SHA256 or "").lower():
        blockers.append("The supplied terms content does not match the configured SHA-256.")
    return {
        "configuration_ready": not blockers,
        "debt_settlement_enabled": config.DEBT_SETTLEMENT_ENABLED,
        "terms_version": config.PURCHASE_TERMS_VERSION,
        "approval_reference": approval_reference,
        "blockers": blockers,
        "additional_gates": [
            "Resolve/rehearse the full PostgreSQL migration chain for a fresh PostgreSQL deployment.",
            "Verify backups, the daily timer, a single API instance, and the approved physical E2E checklist.",
            "Confirm that the hosted URL serves the exact approved bytes and that legal/operations approval is current.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-terms-file", type=Path)
    parser.add_argument("--approval-reference")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    content = args.approved_terms_file.read_bytes() if args.approved_terms_file else None
    result = assess_configuration(settings, approved_content=content,
                                  approval_reference=args.approval_reference, workers=args.workers)
    print(json.dumps(result, indent=2))
    return 0 if result["configuration_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
