from __future__ import annotations
from session_reset_store import initialize_reset_schema, assert_live, blocked

import json
import sqlite3
import time
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from models import EventAction, FusionResult, FusionStatus, PlacementStatus


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class LedgerEntry:
    sequence_no: int
    session_id: str
    result: FusionResult
    sync_status: str
    created_at: str


@dataclass(frozen=True)
class VisionStateEntry:
    session_id: str
    status: str
    baseline: dict
    current: dict
    final: dict | None
    updated_at: str
    pending_interactions: list[dict] = field(default_factory=list)


class EventLedger:
    """Persistent edge source of truth for confirmed and unresolved interactions."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if self.db_path.parent and str(self.db_path.parent) != ".":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def append(self, session_id: str, result: FusionResult) -> bool:
        return bool(self.append_many(session_id, [result]))

    def append_many(self, session_id: str, results: list[FusionResult], *, outbox_writer=None) -> list[FusionResult]:
        """Durably commit all bundle children and resolution links in one transaction."""
        now = _utc_now_iso()
        inserted = []
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            assert_live(connection, session_id)
            for result in results:
                final = connection.execute("SELECT payload_json FROM edge_session_final WHERE session_id=?", (session_id,)).fetchone()
                if final and json.loads(final[0])["final_status"] != "REVIEW_REQUIRED":
                    if not connection.execute("SELECT 1 FROM fusion_event_ledger WHERE event_id=?", (result.event_id,)).fetchone():
                        raise RuntimeError("A payable immutable SESSION_FINAL seals its interaction stream")
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO fusion_event_ledger (
                        event_id, session_id, action, status, sku_id, track_id,
                        source_shelf, destination_shelf, expected_shelf,
                        placement_status, vision_confidence, weight_delta_g,
                        expected_weight_g, weight_match_score,
                        timestamp_monotonic, evidence_json, sync_status,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        result.event_id,
                        session_id,
                        result.action.value if result.action else None,
                        result.status.value,
                        result.sku_id,
                        result.track_id,
                        result.source_shelf,
                        result.destination_shelf,
                        result.expected_shelf,
                        result.placement_status.value,
                        result.vision_confidence,
                        result.weight_delta_g,
                        result.expected_weight_g,
                        result.weight_match_score,
                        result.timestamp_monotonic,
                        json.dumps({**result.evidence, "_fusion_result": {
                            "quantity": result.quantity,
                            "interaction_group_id": result.interaction_group_id,
                            "onset_id": result.onset_id,
                        }}, sort_keys=True, separators=(",", ":")),
                        "pending" if result.status == FusionStatus.CONFIRMED else "not_applicable",
                        now,
                        now,
                    ),
                )
                if cursor.rowcount == 1:
                    inserted.append(result)
                    if result.status == FusionStatus.CONFIRMED and outbox_writer is not None:
                        outbox_writer(connection, session_id, result)
                        connection.execute("UPDATE fusion_event_ledger SET sync_status = 'queued' WHERE event_id = ?", (result.event_id,))
                resolves = result.evidence.get("resolves_unresolved_event_id")
                if cursor.rowcount == 1 and result.status == FusionStatus.CONFIRMED and resolves:
                    connection.execute(
                        "UPDATE fusion_event_ledger SET resolved_by_event_id = ?, updated_at = ? "
                        "WHERE event_id = ? AND status = 'UNRESOLVED' AND resolved_by_event_id IS NULL",
                        (result.event_id, now, resolves),
                    )
                if cursor.rowcount == 1 and result.status == FusionStatus.NO_CHANGE:
                    for resolved_id in result.evidence.get("resolves_unresolved_event_ids", []):
                        connection.execute(
                            "UPDATE fusion_event_ledger SET resolved_by_event_id = ?, updated_at = ? "
                            "WHERE session_id = ? AND event_id = ? AND status = 'UNRESOLVED' "
                            "AND resolved_by_event_id IS NULL",
                            (result.event_id, now, session_id, resolved_id),
                        )
            connection.commit()
        committed_at = time.time() * 1000
        monotonic_ms = time.monotonic() * 1000
        for result in inserted:
            logging.getLogger(__name__).info(
                "LATENCY_STAGE onset=%s event=%s stage=ledger_committed at_ms=%.3f monotonic_ms=%.3f",
                result.onset_id, result.event_id, committed_at, monotonic_ms,
            )
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if blocked(connection, session_id):
                return inserted
            connection.executemany(
                "INSERT OR IGNORE INTO delivery_commit_receipts(event_id, committed_at_unix_ms, committed_at_monotonic_ms) VALUES (?, ?, ?)",
                [(result.event_id, committed_at, monotonic_ms) for result in inserted],
            )
        return inserted

    def commit_trace(self, event_id: str) -> dict:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM delivery_commit_receipts WHERE event_id = ?", (event_id,)).fetchone()
        return ({"ledger_committed_at_unix_ms": row["committed_at_unix_ms"],
                 "ledger_committed_at_monotonic_ms": row["committed_at_monotonic_ms"]} if row else {})

    def save_checkout_state(self, session_id: str, state: dict) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            assert_live(connection, session_id)
            connection.execute("INSERT INTO edge_checkout_state VALUES (?, ?) ON CONFLICT(session_id) "
                               "DO UPDATE SET state_json=excluded.state_json", (session_id, json.dumps(state, sort_keys=True)))

    def load_checkout_state(self, session_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute("SELECT state_json FROM edge_checkout_state WHERE session_id=?", (session_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def load_session_final(self, session_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute("SELECT payload_json FROM edge_session_final WHERE session_id=?", (session_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_session_finals(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute("SELECT payload_json FROM edge_session_final WHERE session_id NOT IN (SELECT session_id FROM session_reset_receipts) ORDER BY created_at DESC").fetchall()
        return [json.loads(row[0]) for row in rows]

    def commit_session_final(self, session_id: str, payload: dict, *, outbox_writer) -> dict:
        """One immutable final decision and outbox in the shared SQLite transaction."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            assert_live(connection, session_id)
            row = connection.execute("SELECT payload_json FROM edge_session_final WHERE session_id=?", (session_id,)).fetchone()
            if row:
                return json.loads(row[0])
            connection.execute("INSERT INTO edge_session_final VALUES (?, ?, ?, ?)",
                               (session_id, payload["final_event_id"], json.dumps(payload, sort_keys=True), _utc_now_iso()))
            outbox_writer(connection, session_id, payload)
            connection.commit()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if blocked(connection, session_id):
                return payload
            connection.execute("INSERT OR IGNORE INTO delivery_commit_receipts VALUES (?, ?, ?)",
                               (payload["final_event_id"], time.time() * 1000, time.monotonic() * 1000))
        return payload

    def list_session(
        self,
        session_id: str,
        *,
        status: FusionStatus | None = None,
    ) -> list[LedgerEntry]:
        sql = "SELECT * FROM fusion_event_ledger WHERE session_id = ?"
        params: list[object] = [session_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status.value)
            if status == FusionStatus.UNRESOLVED:
                sql += " AND resolved_by_event_id IS NULL"
        sql += " ORDER BY sequence_no ASC"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [self._row_to_entry(row) for row in rows]

    def list_pending_confirmed(self, *, limit: int = 100) -> list[LedgerEntry]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM fusion_event_ledger
                WHERE status = 'CONFIRMED' AND sync_status = 'pending'
                ORDER BY sequence_no ASC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_entry(row) for row in rows]

    def list_pending_confirmed_for_session(
        self, session_id: str, *, limit: int = 100
    ) -> list[LedgerEntry]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM fusion_event_ledger
                WHERE session_id = ? AND status = 'CONFIRMED'
                  AND sync_status = 'pending'
                ORDER BY sequence_no ASC LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        return [self._row_to_entry(row) for row in rows]

    def mark_queued(self, event_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE fusion_event_ledger
                SET sync_status = 'queued', updated_at = ?
                WHERE event_id = ?
                """,
                (_utc_now_iso(), event_id),
            )
            connection.commit()

    def mark_unresolved_resolved(self, event_id: str, resolution_event_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE fusion_event_ledger
                SET resolved_by_event_id = ?, updated_at = ?
                WHERE event_id = ? AND status = 'UNRESOLVED'
                  AND resolved_by_event_id IS NULL
                """,
                (resolution_event_id, _utc_now_iso(), event_id),
            )
            connection.commit()

    def count(self, *, status: FusionStatus | None = None) -> int:
        sql = "SELECT COUNT(*) AS count FROM fusion_event_ledger"
        params: tuple[object, ...] = ()
        if status is not None:
            sql += " WHERE status = ?"
            params = (status.value,)
            if status == FusionStatus.UNRESOLVED:
                sql += " AND resolved_by_event_id IS NULL"
        with self._connect() as connection:
            row = connection.execute(sql, params).fetchone()
        return int(row["count"])

    def save_vision_state(
        self,
        session_id: str,
        *,
        status: str,
        baseline: dict,
        current: dict,
        final: dict | None = None,
        pending_interactions: list[dict] | None = None,
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            assert_live(connection, session_id)
            connection.execute(
                """
                INSERT INTO session_vision_state (
                    session_id, status, baseline_json, current_json,
                    final_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    status = excluded.status,
                    baseline_json = excluded.baseline_json,
                    current_json = excluded.current_json,
                    final_json = excluded.final_json,
                    updated_at = excluded.updated_at
                """,
                (
                    session_id,
                    status,
                    json.dumps(baseline, sort_keys=True, separators=(",", ":")),
                    json.dumps({**current, "_pending_interactions": pending_interactions or []}, sort_keys=True, separators=(",", ":")),
                    json.dumps(final, sort_keys=True, separators=(",", ":"))
                    if final is not None
                    else None,
                    now,
                    now,
                ),
            )
            connection.commit()

    def load_vision_state(self, session_id: str) -> VisionStateEntry | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM session_vision_state WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        current = json.loads(row["current_json"])
        pending = current.pop("_pending_interactions", [])
        return VisionStateEntry(
            session_id=row["session_id"],
            status=row["status"],
            baseline=json.loads(row["baseline_json"]),
            current=current,
            final=json.loads(row["final_json"]) if row["final_json"] else None,
            updated_at=row["updated_at"],
            pending_interactions=pending,
        )

    def session_reset_blocked(self, session_id) -> bool:
        with self._connect() as connection:
            return blocked(connection, session_id)

    def _init_db(self) -> None:
        with self._connect() as connection:
            initialize_reset_schema(connection)
            connection.execute("CREATE TABLE IF NOT EXISTS edge_checkout_state (session_id TEXT PRIMARY KEY, state_json TEXT NOT NULL)")
            connection.execute("CREATE TABLE IF NOT EXISTS edge_session_final (session_id TEXT PRIMARY KEY, final_event_id TEXT UNIQUE NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL)")
            connection.execute("CREATE TABLE IF NOT EXISTS delivery_commit_receipts (event_id TEXT PRIMARY KEY, committed_at_unix_ms REAL NOT NULL, committed_at_monotonic_ms REAL NOT NULL)")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS fusion_event_ledger (
                    sequence_no INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE NOT NULL,
                    session_id TEXT NOT NULL,
                    action TEXT,
                    status TEXT NOT NULL,
                    sku_id TEXT,
                    track_id INTEGER,
                    source_shelf TEXT,
                    destination_shelf TEXT,
                    expected_shelf TEXT,
                    placement_status TEXT NOT NULL,
                    vision_confidence REAL,
                    weight_delta_g REAL,
                    expected_weight_g REAL,
                    weight_match_score REAL,
                    timestamp_monotonic REAL NOT NULL,
                    evidence_json TEXT NOT NULL,
                    sync_status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(fusion_event_ledger)"
                ).fetchall()
            }
            if "resolved_by_event_id" not in columns:
                connection.execute(
                    "ALTER TABLE fusion_event_ledger ADD COLUMN resolved_by_event_id TEXT"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_fusion_ledger_session ON fusion_event_ledger(session_id, sequence_no)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_fusion_ledger_sync ON fusion_event_ledger(sync_status, sequence_no)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS session_vision_state (
                    session_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    baseline_json TEXT NOT NULL,
                    current_json TEXT NOT NULL,
                    final_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> LedgerEntry:
        action = EventAction(row["action"]) if row["action"] else None
        evidence = json.loads(row["evidence_json"])
        metadata = evidence.pop("_fusion_result", {})
        result = FusionResult(
            event_id=row["event_id"],
            action=action,
            status=FusionStatus(row["status"]),
            sku_id=row["sku_id"],
            track_id=row["track_id"],
            source_shelf=row["source_shelf"],
            destination_shelf=row["destination_shelf"],
            expected_shelf=row["expected_shelf"],
            placement_status=PlacementStatus(row["placement_status"]),
            vision_confidence=row["vision_confidence"],
            weight_delta_g=row["weight_delta_g"],
            expected_weight_g=row["expected_weight_g"],
            weight_match_score=row["weight_match_score"],
            timestamp_monotonic=float(row["timestamp_monotonic"]),
            evidence=evidence,
            quantity=metadata.get("quantity", 1),
            interaction_group_id=metadata.get("interaction_group_id"),
            onset_id=metadata.get("onset_id", evidence.get("onset_id")),
        )
        return LedgerEntry(
            sequence_no=int(row["sequence_no"]),
            session_id=row["session_id"],
            result=result,
            sync_status=row["sync_status"],
            created_at=row["created_at"],
        )
