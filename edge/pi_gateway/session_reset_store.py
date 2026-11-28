"""Session-scoped reset journal, tombstones and forensic archive.

Each SQLite file is fenced and cleaned in its own transaction. A crash between
files is resumable; never ACK until every configured store reports CLEANED.
This avoids claiming cross-file crash atomicity for SQLite WAL databases.
"""
import json
import sqlite3
from pathlib import Path
from uuid import UUID


class SessionResetBlocked(RuntimeError):
    pass


def initialize_reset_schema(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS session_reset_receipts (
        session_id TEXT PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL, counts_json TEXT NOT NULL DEFAULT '{}',
        archive_json TEXT NOT NULL DEFAULT '{}')""")


def blocked(connection, session_id):
    return bool(session_id and connection.execute(
        "SELECT 1 FROM session_reset_receipts WHERE session_id=?", (str(session_id),)).fetchone())


def assert_live(connection, session_id):
    if blocked(connection, session_id):
        raise SessionResetBlocked(f"Session is permanently fenced after admin reset: {session_id}")


TABLES = ("outbox_queue", "fusion_event_ledger", "edge_session_final", "edge_checkout_state", "session_vision_state")


class SessionResetStore:
    def __init__(self, queue_path, ledger_path):
        self.paths = tuple(dict.fromkeys((Path(queue_path).resolve(), Path(ledger_path).resolve())))
        # These are the actual stores created from active gateway settings.
        # Never create a missing database at a guessed/default location.
        for path in self.paths:
            if not path.is_file():
                raise RuntimeError(f"Active gateway database does not exist: {path}")
            with self._connect(path) as connection:
                initialize_reset_schema(connection)

    @staticmethod
    def _connect(path):
        # A busy external writer must not stall the UART owner. Retry from the
        # journal after the next physical observation instead of waiting here.
        connection = sqlite3.connect(path, timeout=0.05)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def is_blocked(self, session_id):
        for path in self.paths:
            with self._connect(path) as connection:
                if blocked(connection, session_id):
                    return True
        return False

    def cleanup(self, operation_id, session_id):
        operation_id, session_id = str(UUID(operation_id)), str(UUID(session_id))
        # Fence ALL files before deleting from ANY file. Keep these tombstones
        # permanently, including after a completed ACK or demo hard delete.
        for path in self.paths:
            with self._connect(path) as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute("SELECT operation_id FROM session_reset_receipts WHERE session_id=?", (session_id,)).fetchone()
                if row and row[0] != operation_id:
                    raise SessionResetBlocked("Conflicting reset operation for this session")
                connection.execute("INSERT OR IGNORE INTO session_reset_receipts(session_id,operation_id,state) VALUES (?,?,'FENCED')", (session_id, operation_id))
        # Resolve receipt dependencies before deleting parent event IDs. Include
        # archived IDs on retry after one file was already committed.
        event_ids, other_ids = set(), set()
        for path in self.paths:
            with self._connect(path) as connection:
                receipt = connection.execute("SELECT archive_json FROM session_reset_receipts WHERE session_id=?", (session_id,)).fetchone()
                archive = json.loads(receipt[0])
                for rows in archive.values():
                    event_ids.update(row.get("event_id") or row.get("final_event_id") for row in rows)
                available = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for table, column in (("outbox_queue", "event_id"), ("fusion_event_ledger", "event_id"), ("edge_session_final", "final_event_id")):
                    if table not in available:
                        continue
                    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
                    if not {"session_id", column}.issubset(columns):
                        raise RuntimeError(f"Unexpected reset schema: {table}")
                    for row in connection.execute(f"SELECT session_id,{column} FROM {table}"):
                        (event_ids if row[0] == session_id else other_ids).add(row[1])
        event_ids.discard(None)
        if event_ids & other_ids:
            raise RuntimeError("Event identity is shared with an unrelated session; reset needs review")
        stores = []
        for path in self.paths:
            with self._connect(path) as connection:
                connection.execute("BEGIN IMMEDIATE")
                receipt = connection.execute("SELECT * FROM session_reset_receipts WHERE session_id=?", (session_id,)).fetchone()
                if receipt["state"] != "CLEANED":
                    archive, counts = {}, {}
                    available = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    for table in TABLES:
                        if table not in available:
                            continue
                        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
                        if "session_id" not in columns:
                            raise RuntimeError(f"Unexpected reset schema: {table}")
                        rows = connection.execute(f"SELECT * FROM {table} WHERE session_id=?", (session_id,)).fetchall()
                        archive[table] = [dict(row) for row in rows]
                        counts[table] = len(rows)
                        connection.execute(f"DELETE FROM {table} WHERE session_id=?", (session_id,))
                    if "delivery_commit_receipts" in available:
                        rows = []
                        for event_id in sorted(event_ids):
                            rows.extend(connection.execute("SELECT * FROM delivery_commit_receipts WHERE event_id=?", (event_id,)).fetchall())
                            connection.execute("DELETE FROM delivery_commit_receipts WHERE event_id=?", (event_id,))
                        archive["delivery_commit_receipts"] = [dict(row) for row in rows]
                        counts["delivery_commit_receipts"] = len(rows)
                    connection.execute("UPDATE session_reset_receipts SET state='CLEANED', counts_json=?, archive_json=? WHERE session_id=?",
                        (json.dumps(counts, sort_keys=True), json.dumps(archive, sort_keys=True), session_id))
                else:
                    counts = json.loads(receipt["counts_json"])
                stores.append({"store_index": len(stores), "counts": counts})
        return {"operation_id": operation_id, "session_id": session_id, "complete": True, "stores": stores}
