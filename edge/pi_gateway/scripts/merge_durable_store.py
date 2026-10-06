#!/usr/bin/env python3
"""Offline copy migration. Stop gateway first; source DBs are never modified."""
import argparse
import sqlite3
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from event_ledger import EventLedger
from durable_queue import DurableQueue


def merge(ledger_path: Path, queue_path: Path, destination: Path) -> None:
    if destination.exists() or destination.resolve() in {ledger_path.resolve(), queue_path.resolve()}:
        raise ValueError("Destination must be a new file, distinct from both sources")
    for source in (ledger_path, queue_path):
        if not source.is_file():
            raise ValueError(f"Missing source: {source}")
    # Backup API includes committed WAL pages. Exclusive creation prevents
    # replacing an existing recovery artifact, including a concurrent invocation.
    destination.touch(exist_ok=False)
    with sqlite3.connect(queue_path) as source, sqlite3.connect(destination) as target:
        source.backup(target)
    EventLedger(destination)
    DurableQueue(destination)
    with sqlite3.connect(destination) as target:
        target.execute("ATTACH DATABASE ? AS ledger_source", (str(ledger_path),))
        target.execute("BEGIN IMMEDIATE")
        for table in ("fusion_event_ledger", "session_vision_state", "session_pending_interactions", "delivery_commit_receipts"):
            if not target.execute("SELECT 1 FROM ledger_source.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue
            source_columns = [row[1] for row in target.execute(f'PRAGMA ledger_source.table_info("{table}")')]
            target_columns = {row[1] for row in target.execute(f'PRAGMA main.table_info("{table}")')}
            # Instantiate matching ledger schema before copying; never silently
            # drop a newer source column.
            if not set(source_columns) <= target_columns:
                raise ValueError(f"Unsupported source schema for {table}; keep the original DBs")
            columns = ', '.join('"' + name.replace('"', '""') + '"' for name in source_columns)
            target.execute(f'INSERT INTO main."{table}" ({columns}) SELECT {columns} FROM ledger_source."{table}"')
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Merged store failed integrity check")
        target.commit()
    print(f"Validated {destination}. Set EVENT_LEDGER_DB_PATH and PI_QUEUE_DB_PATH to this same file.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path, required=True)
    parser.add_argument('--queue', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    merge(args.ledger, args.queue, args.output)
