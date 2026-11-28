from __future__ import annotations

import json
import sqlite3
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


COMMERCE_TYPES = (
    "device_event:product_interaction", "device_event:door_closed",
    "device_event:cart_ready", "session:finalize_cart",
    "session:session_final",
    # These establish the session state required by product_interaction.
    "device_event:unlock_sent", "device_event:unlock_failed", "device_event:door_opened",
)
COALESCIBLE_TYPES = ("telemetry:weight", "telemetry:hardware_status", "telemetry:temp_cart")
_COMMERCE_SQL = ",".join(f"'{kind}'" for kind in COMMERCE_TYPES)
_PRIORITY_SQL = f"CASE WHEN item_type IN ({_COMMERCE_SQL}) THEN 0 WHEN item_type IN ('telemetry:temp_cart', 'device_event:checkout_started') THEN 1 ELSE 2 END"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_dt(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


@dataclass(frozen=True)
class QueueItem:
    id: int
    event_id: str
    correlation_id: str
    idempotency_key: str
    sequence_no: int | None
    session_id: str | None
    device_id: str | None
    cabinet_id: str | None
    item_type: str
    endpoint: str
    method: str
    headers: dict[str, str]
    payload: dict[str, Any]
    status: str
    attempt_count: int
    max_attempts: int | None
    last_error: str | None
    next_attempt_at: datetime | None
    created_at: datetime
    updated_at: datetime
    sent_at: datetime | None
    ack_status_code: int | None
    ack_response: dict[str, Any] | None

    @property
    def priority(self) -> int:
        return 0 if self.item_type in COMMERCE_TYPES else 1 if self.item_type in {"telemetry:temp_cart", "device_event:checkout_started"} else 2


from session_reset_store import initialize_reset_schema, assert_live, blocked


class DurableQueue:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if self.db_path.parent and str(self.db_path.parent) != ".":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def enqueue(
        self,
        *,
        item_type: str,
        endpoint: str,
        method: str = "POST",
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        session_id: str | None = None,
        device_id: str | None = None,
        cabinet_id: str | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        event_id: str | None = None,
        max_attempts: int | None = None,
        dedupe_by_idempotency: bool = True,
        connection: sqlite3.Connection | None = None,
    ) -> QueueItem:
        resolved_correlation_id = correlation_id or f"corr-{uuid4().hex}"
        resolved_event_id = event_id or f"evt-{uuid4().hex}"
        resolved_idempotency_key = idempotency_key or resolved_correlation_id

        now = utc_now()
        with (nullcontext(connection) if connection is not None else self._connect()) as conn:
            if connection is None:
                conn.execute("BEGIN IMMEDIATE")
            assert_live(conn, session_id or payload.get("session_id"))
            if dedupe_by_idempotency:
                row = conn.execute(
                    "SELECT * FROM outbox_queue WHERE event_id = ? OR idempotency_key = ? ORDER BY id LIMIT 1",
                    (resolved_event_id, resolved_idempotency_key),
                ).fetchone()
                if row is not None:
                    return self._row_to_item(row)
            sequence_no = int(conn.execute(
                "SELECT COALESCE(MAX(sequence_no), 0) + 1 FROM outbox_queue"
            ).fetchone()[0])
            # Keep immutable audit rows, and never replace an in-flight request
            # or a product child. Coalescing is scoped to device/cabinet/session.
            if item_type in COALESCIBLE_TYPES:
                conn.execute(
                    "UPDATE outbox_queue SET status = 'superseded', updated_at = ? "
                    "WHERE status = 'pending' AND item_type = ? AND session_id IS ? "
                    "AND device_id IS ? AND cabinet_id IS ?",
                    (_format_dt(now), item_type, session_id, device_id, cabinet_id),
                )
            cursor = conn.execute(
                """
                INSERT INTO outbox_queue (
                    event_id, correlation_id, idempotency_key, sequence_no,
                    session_id, device_id, cabinet_id, item_type, endpoint, method,
                    headers_json, payload_json, status, attempt_count, max_attempts,
                    next_attempt_at, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?)
                """,
                (
                    resolved_event_id,
                    resolved_correlation_id,
                    resolved_idempotency_key,
                    sequence_no,
                    session_id,
                    device_id,
                    cabinet_id,
                    item_type,
                    endpoint,
                    method.upper(),
                    self._dumps(headers or {}),
                    self._dumps(payload),
                    max_attempts,
                    _format_dt(now),
                    _format_dt(now),
                    _format_dt(now),
                ),
            )
            row = conn.execute("SELECT * FROM outbox_queue WHERE id = ?", (cursor.lastrowid,)).fetchone()
            if connection is None:
                conn.commit()
            return self._row_to_item(row)

    def get_by_id(self, item_id: int) -> QueueItem:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM outbox_queue WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise KeyError(f"Queue item not found: {item_id}")
        return self._row_to_item(row)

    def commit_receipt(self, event_id: str) -> dict:
        with self._connect() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'delivery_commit_receipts'").fetchone():
                return {}
            row = conn.execute("SELECT committed_at_unix_ms FROM delivery_commit_receipts WHERE event_id = ?", (event_id,)).fetchone()
        return {"X-Pi-Ledger-Committed-Ms": str(row[0])} if row else {}

    def get_pending_by_idempotency_key(self, idempotency_key: str) -> QueueItem | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM outbox_queue
                WHERE idempotency_key = ?
                  AND status = 'pending'
                ORDER BY id ASC
                LIMIT 1
                """,
                (idempotency_key,),
            ).fetchone()
        return self._row_to_item(row) if row else None

    def get_latest_by_idempotency_key(self, idempotency_key: str) -> QueueItem | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM outbox_queue
                WHERE idempotency_key = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (idempotency_key,),
            ).fetchone()
        return self._row_to_item(row) if row else None

    def list_due(self, *, limit: int = 50, lane: str | None = None) -> list[QueueItem]:
        now = _format_dt(utc_now())
        if lane not in {None, "commerce", "telemetry"}:
            raise ValueError("Unknown outbox lane")
        lane_filter = "" if lane is None else (
            f"AND ({_PRIORITY_SQL}) {'= 0' if lane == 'commerce' else '>= 1'}"
        )
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM outbox_queue
                WHERE status = 'pending'
                  AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                  {lane_filter}
                  AND (item_type NOT IN ({_COMMERCE_SQL}, 'telemetry:temp_cart') OR NOT EXISTS (
                    SELECT 1 FROM outbox_queue AS prior
                    WHERE prior.session_id = outbox_queue.session_id AND prior.id < outbox_queue.id
                      AND prior.item_type IN ({_COMMERCE_SQL})
                      AND (prior.status IN ('failed', 'dead_letter', 'inflight')
                           OR (prior.status = 'pending' AND prior.next_attempt_at > ?))
                  ))
                ORDER BY ({_PRIORITY_SQL}) ASC, sequence_no ASC, id ASC
                LIMIT ?
                """,
                (now, now, limit),
            ).fetchall()
        return [self._row_to_item(row) for row in rows]

    def list_all(self) -> list[QueueItem]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM outbox_queue ORDER BY id ASC").fetchall()
        return [self._row_to_item(row) for row in rows]

    def has_unacknowledged_product_before(self, item: QueueItem) -> bool:
        """Commerce snapshots/checkout must not overtake a retry-delayed child."""
        if not item.session_id:
            return False
        prior_types = _COMMERCE_SQL + (", 'device_event:checkout_started'" if item.item_type == "session:session_final" else "")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM outbox_queue WHERE session_id = ? AND id < ? "
                f"AND item_type IN ({prior_types}) AND status NOT IN ('sent', 'superseded') LIMIT 1",
                (item.session_id, item.id),
            ).fetchone()
        return row is not None

    def has_unacknowledged_open_before(self, item: QueueItem) -> bool:
        with self._connect() as connection:
            return connection.execute("SELECT 1 FROM outbox_queue WHERE session_id=? AND id<? "
                "AND item_type IN ('device_event:unlock_sent','device_event:door_opened') "
                "AND status NOT IN ('sent','superseded') LIMIT 1", (item.session_id, item.id)).fetchone() is not None

    def claim(self, item_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE outbox_queue SET status = 'inflight' WHERE id = ? AND status = 'pending' "
                "AND (next_attempt_at IS NULL OR next_attempt_at <= ?)",
                (item_id, _format_dt(utc_now())),
            )
        return cursor.rowcount == 1

    def recover_inflight(self) -> None:
        """Called once at sync startup, before any HTTP worker is started."""
        with self._connect() as conn:
            conn.execute("UPDATE outbox_queue SET status = 'pending' WHERE status = 'inflight'")

    def quarantine(self, item_id: int, *, status_code: int, error: str, response_json: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE outbox_queue SET status = 'dead_letter', attempt_count = attempt_count + 1, "
                "last_error = ?, next_attempt_at = NULL, updated_at = ?, ack_status_code = ?, "
                "ack_response_json = ? WHERE id = ?",
                (error, _format_dt(utc_now()), status_code, self._dumps(response_json), item_id),
            )

    def count_by_status(self, status: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM outbox_queue WHERE status = ?", (status,)).fetchone()
        return int(row["count"])

    def count_all(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM outbox_queue").fetchone()
        return int(row["count"])

    def mark_sent(self, item_id: int, *, status_code: int, response_json: dict[str, Any] | None) -> None:
        now = _format_dt(utc_now())
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE outbox_queue
                SET status = 'sent',
                    sent_at = ?,
                    updated_at = ?,
                    ack_status_code = ?,
                    ack_response_json = ?,
                    last_error = NULL
                WHERE id = ?
                """,
                (now, now, status_code, self._dumps(response_json or {}), item_id),
            )
            conn.commit()

    def mark_failed(
        self,
        item_id: int,
        *,
        error: str,
        retry_delay_seconds: float,
    ) -> None:
        item = self.get_by_id(item_id)
        attempt_count = item.attempt_count + 1
        terminal = item.max_attempts is not None and attempt_count >= item.max_attempts
        status = "failed" if terminal else "pending"
        next_attempt_at = None if terminal else utc_now() + timedelta(seconds=retry_delay_seconds)
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE outbox_queue
                SET status = ?,
                    attempt_count = ?,
                    last_error = ?,
                    next_attempt_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    attempt_count,
                    error,
                    _format_dt(next_attempt_at) if next_attempt_at else None,
                    _format_dt(now),
                    item_id,
                ),
            )
            conn.commit()

    def next_sequence_no(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(sequence_no), 0) + 1 AS next_sequence FROM outbox_queue").fetchone()
        return int(row["next_sequence"])

    def session_reset_blocked(self, session_id) -> bool:
        with self._connect() as connection:
            return blocked(connection, session_id)

    def _init_db(self) -> None:
        with self._connect() as conn:
            initialize_reset_schema(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS outbox_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE NOT NULL,
                    correlation_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    sequence_no INTEGER,
                    session_id TEXT,
                    device_id TEXT,
                    cabinet_id TEXT,
                    item_type TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    method TEXT NOT NULL,
                    headers_json TEXT,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER,
                    last_error TEXT,
                    next_attempt_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    sent_at TEXT,
                    ack_status_code INTEGER,
                    ack_response_json TEXT
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS ix_outbox_queue_status_next ON outbox_queue(status, next_attempt_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_outbox_queue_session_id ON outbox_queue(session_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_outbox_queue_correlation_id ON outbox_queue(correlation_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_outbox_queue_idempotency_key ON outbox_queue(idempotency_key)")
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _dumps(value: dict[str, Any]) -> str:
        return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))

    @staticmethod
    def _loads(value: str | None) -> dict[str, Any]:
        if not value:
            return {}
        loaded = json.loads(value)
        return loaded if isinstance(loaded, dict) else {}

    def _row_to_item(self, row: sqlite3.Row) -> QueueItem:
        return QueueItem(
            id=int(row["id"]),
            event_id=row["event_id"],
            correlation_id=row["correlation_id"],
            idempotency_key=row["idempotency_key"],
            sequence_no=row["sequence_no"],
            session_id=row["session_id"],
            device_id=row["device_id"],
            cabinet_id=row["cabinet_id"],
            item_type=row["item_type"],
            endpoint=row["endpoint"],
            method=row["method"],
            headers=self._loads(row["headers_json"]),
            payload=self._loads(row["payload_json"]),
            status=row["status"],
            attempt_count=int(row["attempt_count"]),
            max_attempts=row["max_attempts"],
            last_error=row["last_error"],
            next_attempt_at=_parse_dt(row["next_attempt_at"]),
            created_at=_parse_dt(row["created_at"]) or utc_now(),
            updated_at=_parse_dt(row["updated_at"]) or utc_now(),
            sent_at=_parse_dt(row["sent_at"]),
            ack_status_code=row["ack_status_code"],
            ack_response=self._loads(row["ack_response_json"]) if row["ack_response_json"] else None,
        )
