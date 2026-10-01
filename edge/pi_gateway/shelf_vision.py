from __future__ import annotations

import logging
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from typing import Callable
from uuid import NAMESPACE_URL, uuid5

from event_ledger import EventLedger
from inference_scheduler import InferenceWorker
from models import EventAction, ShelfInventory, VisionCandidate, WeightEvent
from shelf_config import ShelfConfiguration


logger = logging.getLogger(__name__)


@dataclass
class ShelfVisionState:
    session_id: str
    baseline: dict[str, ShelfInventory] = field(default_factory=dict)
    current: dict[str, ShelfInventory] = field(default_factory=dict)
    final: dict[str, ShelfInventory] = field(default_factory=dict)
    status: str = "awaiting_baseline"

    @property
    def baseline_valid(self) -> bool:
        return self.status not in {
            "awaiting_baseline",
            "baseline_pending",
            "baseline_invalid",
        } and bool(self.baseline)


class ShelfVisionCoordinator:
    """Coordinates session vision jobs without performing inference on caller threads."""

    def __init__(
        self,
        *,
        worker: InferenceWorker,
        ledger: EventLedger,
        shelves: ShelfConfiguration,
        burst_frames: int,
        baseline_frames: int,
        final_frames: int,
        active_shelves: tuple[str, ...] | None = None,
        inventory_provider: Callable[[], Future[dict[str, dict[str, int]] | None]] | None = None,
    ) -> None:
        self._worker = worker
        self._ledger = ledger
        self._shelves = shelves
        self._active_shelves = (
            tuple(shelves.shelves) if active_shelves is None else active_shelves
        )
        if (
            not self._active_shelves
            or len(set(self._active_shelves)) != len(self._active_shelves)
            or not set(self._active_shelves).issubset(shelves.shelves)
        ):
            raise ValueError("Active shelves must be unique configured shelf IDs")
        self._burst_frames = max(2, burst_frames)
        self._baseline_frames = max(2, baseline_frames)
        self._final_frames = max(2, final_frames)
        self._state: ShelfVisionState | None = None
        self._baseline_jobs: dict[str, Future[ShelfInventory]] = {}
        self._interaction_jobs: list[tuple[WeightEvent, Future[ShelfInventory]]] = []
        self._submitted_weight_ids: set[str] = set()
        self._final_jobs: dict[str, Future[ShelfInventory]] = {}
        self._inventory_provider = inventory_provider
        self._baseline_inventory_future: Future | None = None

    @property
    def active_shelves(self) -> tuple[str, ...]:
        return self._active_shelves

    @property
    def state(self) -> ShelfVisionState | None:
        return self._state

    @property
    def has_pending_interactions(self) -> bool:
        return bool(self._interaction_jobs)

    def start_session(self, session_id: str) -> bool:
        self._submitted_weight_ids = {
            str(entry.result.evidence["weight_event_id"])
            for entry in self._ledger.list_session(session_id)
            if entry.result.evidence.get("weight_event_id")
        }
        persisted = self._ledger.load_vision_state(session_id)
        if persisted is None:
            self._state = ShelfVisionState(session_id=session_id)
            return False
        self._state = ShelfVisionState(
            session_id=session_id,
            baseline=self._decode_inventory_map(persisted.baseline),
            current=self._decode_inventory_map(persisted.current),
            final=self._decode_inventory_map(persisted.final or {}),
            status=persisted.status,
        )
        if self._state.baseline_valid and set(self._state.baseline) != set(self._active_shelves):
            # Never silently discard a shelf's session evidence or capture a
            # replacement baseline after shopping has already begun.
            raise RuntimeError(
                "ACTIVE_SHELVES differs from the persisted session baseline; "
                "restore the session's shelf configuration before recovery"
            )
        if self._state.status == "final_pending":
            # Futures cannot survive a process restart. Requeue final capture
            # once the configured load cells are stable again.
            self._state.status = "door_closed"
        logger.info(
            "VISION_STATE_RECOVERED session=%s status=%s shelves=%s",
            session_id,
            persisted.status,
            sorted(self._state.baseline),
        )
        return self._state.baseline_valid

    def end_session(self) -> None:
        self._state = None
        self._baseline_jobs.clear()
        self._interaction_jobs.clear()
        self._final_jobs.clear()
        self._baseline_inventory_future = None

    def request_baseline(self) -> bool:
        state = self._require_state()
        if state.baseline_valid or self._baseline_jobs:
            return False
        state.status = "baseline_pending"
        self._baseline_jobs = {
            shelf_id: self._worker.submit(
                shelf_id,
                purpose="baseline",
                frame_count=self._baseline_frames,
            )
            for shelf_id in self._active_shelves
        }
        return True

    def poll_baseline(self) -> bool | None:
        state = self._require_state()
        if not self._baseline_jobs or not all(job.done() for job in self._baseline_jobs.values()):
            return None
        # HTTP runs independently after vision capture and never on the model
        # worker or UART polling thread. Each retry fetches a fresh stock view.
        if self._baseline_inventory_future is None and self._inventory_provider is not None:
            self._baseline_inventory_future = self._inventory_provider()
        if self._baseline_inventory_future is not None and not self._baseline_inventory_future.done():
            return None
        backend_inventory = None
        if self._baseline_inventory_future is not None:
            try:
                backend_inventory = self._baseline_inventory_future.result()
            except Exception:
                logger.exception("BASELINE_INVENTORY_UNAVAILABLE session=%s", state.session_id)
        self._baseline_inventory_future = None
        inventories = self._collect_jobs(self._baseline_jobs)
        self._baseline_jobs = {}
        self._validate_baseline_inventory(inventories, backend_inventory)
        valid = self._valid_inventory_set(inventories)
        state.baseline = inventories
        state.current = dict(inventories)
        state.status = "active" if valid else "baseline_invalid"
        self._persist()
        return valid

    def _validate_baseline_inventory(
        self, inventories: dict[str, ShelfInventory], backend_inventory: dict | None,
    ) -> None:
        """Validate current camera stock against a fresh backend stock snapshot."""
        for shelf_id, inventory in inventories.items():
            expected = backend_inventory.get(shelf_id) if backend_inventory is not None else None
            if expected is None:
                logger.warning(
                    "BASELINE_INVENTORY_UNAVAILABLE session=%s shelf=%s",
                    self._require_state().session_id, shelf_id,
                )
                inventories[shelf_id] = replace(
                    inventory, valid=False, invalid_reason="backend_inventory_unavailable"
                )
                continue
            if not inventory.valid:
                continue
            skus = set(expected) | set(inventory.counts)
            detected_counts = {sku: inventory.counts.get(sku, 0) for sku in sorted(skus)}
            expected_counts = {sku: expected.get(sku, 0) for sku in sorted(skus)}
            if detected_counts != expected_counts:
                logger.warning(
                    "BASELINE_INVENTORY_MISMATCH session=%s shelf=%s detected=%s backend=%s",
                    self._require_state().session_id,
                    shelf_id,
                    detected_counts,
                    expected_counts,
                )
                inventories[shelf_id] = replace(
                    inventory, valid=False, invalid_reason="baseline_inventory_mismatch"
                )
            else:
                logger.info(
                    "BASELINE_INVENTORY_MATCH session=%s shelf=%s detected=%s backend=%s",
                    self._require_state().session_id, shelf_id, detected_counts, expected_counts,
                )

    def submit_weight_event(self, event: WeightEvent) -> None:
        state = self._require_state()
        if not state.baseline_valid or event.shelf_id not in self._active_shelves:
            return
        if event.event_id in self._submitted_weight_ids:
            return
        self._interaction_jobs.append(
            (
                event,
                self._worker.submit(
                    event.shelf_id,
                    purpose="interaction",
                    frame_count=self._burst_frames,
                ),
            )
        )
        self._submitted_weight_ids.add(event.event_id)
        logger.info(
            "INTERACTION_BURST_SUBMITTED session=%s event=%s shelf=%s direction=%s delta_g=%.2f frames=%d",
            state.session_id, event.event_id, event.shelf_id,
            event.direction.value, event.delta_weight_g, self._burst_frames,
        )

    def mark_door_opened(self) -> None:
        state = self._require_state()
        if state.status == "active":
            state.status = "door_open"
            self._persist()

    def mark_door_closed(self) -> None:
        state = self._require_state()
        if state.status in {"active", "door_open"}:
            state.status = "door_closed"
            self._persist()

    def poll_interactions(self) -> list[VisionCandidate]:
        state = self._require_state()
        pending: list[tuple[WeightEvent, Future[ShelfInventory]]] = []
        candidates: list[VisionCandidate] = []
        for event, job in self._interaction_jobs:
            if not job.done():
                pending.append((event, job))
                continue
            try:
                inventory = job.result()
            except Exception as exc:
                logger.error("Vision burst failed | event=%s error=%s", event.event_id, exc)
                inventory = ShelfInventory(
                    shelf_id=event.shelf_id,
                    counts={},
                    confidences={},
                    captured_at_monotonic=event.timestamp_monotonic,
                    valid=False,
                    invalid_reason="inference_job_failed",
                )
            previous = state.current.get(event.shelf_id)
            logger.info(
                "INTERACTION_BURST_RESULT session=%s event=%s shelf=%s valid=%s previous=%s current=%s frames=%s",
                state.session_id, event.event_id, event.shelf_id, inventory.valid,
                previous.counts if previous else None, inventory.counts,
                inventory.frame_sequences,
            )
            candidate = self._candidate_from_inventory(event, previous, inventory)
            candidates.append(candidate)
            if inventory.valid:
                state.current[event.shelf_id] = inventory
                self._persist()
        self._interaction_jobs = pending
        return candidates

    def request_final_inventory(self) -> bool:
        state = self._require_state()
        if self._final_jobs or state.status == "reconciled":
            return False
        state.status = "final_pending"
        self._persist()
        self._final_jobs = {
            shelf_id: self._worker.submit(
                shelf_id,
                purpose="final",
                frame_count=self._final_frames,
            )
            for shelf_id in self._active_shelves
        }
        return True

    def poll_final_inventory(self) -> dict[str, ShelfInventory] | None:
        state = self._require_state()
        if not self._final_jobs or not all(job.done() for job in self._final_jobs.values()):
            return None
        inventories = self._collect_jobs(self._final_jobs)
        self._final_jobs = {}
        state.final = inventories
        # A final snapshot may legitimately contain a catalogued product on the
        # wrong shelf. Keep that snapshot valid so reconciliation can emit a
        # confirmed interaction with WRONG_SHELF placement evidence.
        state.status = (
            "final_ready"
            if self._valid_inventory_set(inventories, enforce_shelf_mapping=False)
            else "final_invalid"
        )
        self._persist()
        return inventories

    def mark_reconciled(self) -> None:
        state = self._require_state()
        state.status = "reconciled"
        self._persist()

    def _candidate_from_inventory(
        self,
        event: WeightEvent,
        previous: ShelfInventory | None,
        current: ShelfInventory,
    ) -> VisionCandidate:
        action = event.direction
        sku: str | None = None
        confidence = 0.0
        changes: dict[str, int] = {}
        if previous is not None and current.valid:
            all_skus = set(previous.counts) | set(current.counts)
            for candidate_sku in all_skus:
                before = previous.counts.get(candidate_sku, 0)
                after = current.counts.get(candidate_sku, 0)
                directional_change = before - after if action == EventAction.PICKUP else after - before
                if directional_change > 0:
                    changes[candidate_sku] = directional_change
            if len(changes) == 1:
                sku = next(iter(changes))
                confidence = current.confidences.get(
                    sku, previous.confidences.get(sku, 0.0)
                )
        shelf = event.shelf_id
        return VisionCandidate(
            candidate_id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"vision-burst|{event.event_id}|{current.frame_sequences}",
                )
            ),
            action=action,
            track_id=0,
            sku_id=sku,
            stable_label_confidence=confidence,
            source_shelf=shelf if action == EventAction.PICKUP else None,
            destination_shelf=shelf if action == EventAction.RETURN else None,
            trajectory=(shelf, "burst_inventory"),
            timestamp_monotonic=event.timestamp_monotonic,
            frame_seq=max(current.frame_sequences, default=0),
            label_scores=current.confidences,
            evidence={
                "mode": "count_voted_burst",
                "weight_event_id": event.event_id,
                "direction": action.value,
                "previous_counts": previous.counts if previous else None,
                "current_counts": current.counts,
                "count_changes": changes,
                "frames": list(current.frame_sequences),
                "valid": current.valid,
                "invalid_reason": current.invalid_reason,
            },
        )

    def _valid_inventory_set(
        self,
        inventories: dict[str, ShelfInventory],
        *,
        enforce_shelf_mapping: bool = True,
    ) -> bool:
        if set(inventories) != set(self._active_shelves):
            return False
        for shelf_id, inventory in inventories.items():
            if not inventory.valid:
                return False
            if enforce_shelf_mapping:
                allowed = set(self._shelves.expected_skus(shelf_id))
                if any(
                    count > 0 and sku not in allowed
                    for sku, count in inventory.counts.items()
                ):
                    return False
        return True

    @staticmethod
    def _collect_jobs(
        jobs: dict[str, Future[ShelfInventory]],
    ) -> dict[str, ShelfInventory]:
        inventories: dict[str, ShelfInventory] = {}
        for shelf_id, job in jobs.items():
            try:
                inventories[shelf_id] = job.result()
            except Exception as exc:
                inventories[shelf_id] = ShelfInventory(
                    shelf_id=shelf_id,
                    counts={},
                    confidences={},
                    captured_at_monotonic=0.0,
                    valid=False,
                    invalid_reason=f"inference_job_failed:{type(exc).__name__}",
                )
        return inventories

    def _persist(self) -> None:
        state = self._require_state()
        self._ledger.save_vision_state(
            state.session_id,
            status=state.status,
            baseline=self._encode_inventory_map(state.baseline),
            current=self._encode_inventory_map(state.current),
            final=self._encode_inventory_map(state.final) if state.final else None,
        )

    def _require_state(self) -> ShelfVisionState:
        if self._state is None:
            raise RuntimeError("No active shelf vision session")
        return self._state

    @staticmethod
    def _encode_inventory_map(inventories: dict[str, ShelfInventory]) -> dict:
        return {shelf_id: inventory.to_dict() for shelf_id, inventory in inventories.items()}

    @staticmethod
    def _decode_inventory_map(payload: dict) -> dict[str, ShelfInventory]:
        return {
            shelf_id: ShelfInventory.from_dict(inventory)
            for shelf_id, inventory in payload.items()
        }
