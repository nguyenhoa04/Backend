"""One-shot daily debt processing; importing it does not start a scheduler."""
import argparse
from dataclasses import asdict
import json
import logging

from app.core.config import settings
from app.services.debt_processing_service import DebtProcessingJob, DebtProcessingResult


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Read-only preview; no notification or status changes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if not (settings.DEBT_SETTLEMENT_ENABLED and settings.DEBT_PROCESSING_JOB_ENABLED):
        print(json.dumps(asdict(DebtProcessingResult(dry_run=args.dry_run))))
        return 0
    # No connection, migrations, or table creation when either gate is off.
    from app.db.session import SessionLocal
    result = DebtProcessingJob(SessionLocal).run(dry_run=args.dry_run)
    print(json.dumps(asdict(result), sort_keys=True))
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
