from __future__ import annotations

import logging
import json
import math
import time
from concurrent.futures import Future
from dataclasses import asdict, dataclass, field, replace
from typing import Callable
from uuid import NAMESPACE_URL, uuid5

from event_ledger import EventLedger
from final_reconciliation import FinalInventoryReconciler
from inference_scheduler import InferenceWorker
from models import EventAction, FusionResult, FusionStatus, ShelfInventory, VisionCandidate, WeightEvent, WeightOnset, WeightReading
from shelf_config import ShelfConfiguration
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine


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


@dataclass
class _InteractionJob:
    event: WeightEvent
    future: Future[ShelfInventory]
    previous: ShelfInventory | None = None
    retried: bool = False
    speculative_started_at: float | None = None
    physical_trigger_at_unix_ms: float | None = None
    latency_trace: dict | None = None
    retry_not_before: float = 0.0


@dataclass
class _SpeculativeJob:
    future: Future[ShelfInventory]
    previous: ShelfInventory
    reference_weight_g: float
    delta_g: float
    started_at: float
    trigger_at_unix_ms: float
    spread_g: float
    compatible: bool = True
    onset_id: str | None = None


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
        fusion: SensorFusionEngine | None = None,
        retry_enabled: bool = True,
        retry_frames: int = 2,
        retry_delay_seconds: float = 0.0,
        weight_noise_tolerance_g: float = 0.0,
        cart_quantity_provider: Callable[[str], int] | None = None,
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
        self._burst_frames = max(1, burst_frames)
        self._baseline_frames = max(2, baseline_frames)
        self._final_frames = max(2, final_frames)
        if not 2 <= retry_frames <= 8:
            raise ValueError("VISION_INTERACTION_RETRY_FRAMES must be between 2 and 8")
        self._retry_enabled = retry_enabled
        self._retry_frames = retry_frames
        if not math.isfinite(retry_delay_seconds) or not 0 <= retry_delay_seconds <= 5:
            raise ValueError("Interaction retry delay must be between 0 and 5 seconds")
        self._retry_delay_seconds = retry_delay_seconds
        self._weight_noise_tolerance_g = weight_noise_tolerance_g
        self._cart_quantity_provider = cart_quantity_provider
        self._fusion = fusion or SensorFusionEngine(
            catalog=load_default_catalog(shelves), shelves=shelves, config=SensorFusionConfig(),
        )
        self._state: ShelfVisionState | None = None
        self._baseline_jobs: dict[str, Future[ShelfInventory]] = {}
        self._interaction_jobs: list[_InteractionJob] = []
        self._speculative_jobs: dict[str, _SpeculativeJob] = {}
        self._awaiting_commit: dict[str, dict] = {}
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
        return bool(self._interaction_jobs or self._awaiting_commit)

    @property
    def pending_shelves(self) -> set[str]:
        return {job.event.shelf_id for job in self._interaction_jobs} | set(self._speculative_jobs)

    def discard_inactive_speculations(self, active_onset_ids: set[str]) -> None:
        for shelf, job in list(self._speculative_jobs.items()):
            if job.onset_id not in active_onset_ids:
                job.future.cancel()
                del self._speculative_jobs[shelf]

    def start_session(self, session_id: str) -> bool:
        self._discard_speculations()
        self._interaction_jobs.clear()
        self._awaiting_commit.clear()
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
        # Use the calibration frozen before unlock, not a fresh backend edit
        # halfway through recovery of a customer's physical evidence.
        saved_calibration = {sku: values for inventory in self._state.baseline.values()
                             for sku, values in inventory.weight_calibration.items()}
        if saved_calibration:
            self._fusion.catalog.apply_weight_calibration(saved_calibration)
            logger.info("PRODUCT_CALIBRATION_RESTORED session=%s skus=%s", session_id, sorted(saved_calibration))
        # Legacy code advanced `current` even for unresolved/occluded frames.
        # Recover physical accounting from the durable baseline + confirmed
        # movements, including the crash between ledger commit and vision ACK.
        self._rebuild_confirmed_reference()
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
        for record in persisted.pending_interactions:
            event = WeightEvent(**record["event"])
            if event.event_id in self._submitted_weight_ids:
                # A crash can occur after the unresolved ledger commit but
                # before realtime catch-up/ACK. Reuse its durable image once;
                # fusion dedupes the old result, reconciliation may finish it.
                if not record.get("inventory") or any(
                    entry.result.status == FusionStatus.CONFIRMED
                    and entry.result.evidence.get("weight_event_id") == event.event_id
                    for entry in self._ledger.list_session(session_id)
                ):
                    continue
            previous = ShelfInventory.from_dict(record["previous"]) if record.get("previous") else None
            reference = self._state.current.get(event.shelf_id)
            if previous is not None and reference is not None and previous.counts != reference.counts:
                # A legacy pending record may also carry the poisoned anchor.
                # Read the confirmed reference when this job reaches its turn.
                logger.info("VISION_REFERENCE_REBASED_PENDING event=%s shelf=%s", event.event_id, event.shelf_id)
                previous = None
            if record.get("inventory"):
                future = Future()
                future.set_result(ShelfInventory.from_dict(record["inventory"]))
            elif record.get("retry_deferred") and self._retry_delay_seconds > 0:
                # Monotonic deadlines do not survive reboot. Start a bounded
                # fresh-frame grace period rather than restoring a stale clock.
                future = Future()
            else:
                future = self._submit_interaction(
                    event.shelf_id, onset_id=event.onset_id, purpose="interaction_retry" if record.get("retried") else "interaction",
                    frame_count=self._retry_frames if record.get("retried") else self._burst_frames,
                )
            self._interaction_jobs.append(_InteractionJob(event, future, previous, record.get("retried", False),
                                                         physical_trigger_at_unix_ms=record.get("physical_trigger_at_unix_ms"),
                                                         latency_trace=record.get("latency_trace"),
                                                         retry_not_before=time.monotonic() + self._retry_delay_seconds
                                                         if record.get("retry_deferred") and self._retry_delay_seconds > 0 else 0.0))
            self._submitted_weight_ids.add(event.event_id)
            # Recover the independent weight evidence before delivering a
            # persisted candidate. This never mutates a cart by itself.
            self._fusion.ingest_weight(event)
        self._persist()
        return self._state.baseline_valid

    def end_session(self) -> None:
        self._discard_speculations()
        self._state = None
        self._baseline_jobs.clear()
        self._interaction_jobs.clear()
        self._awaiting_commit.clear()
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
        calibration = getattr(backend_inventory, "weight_calibration", {})
        if valid and calibration:
            allowed = {sku for shelf in self._active_shelves for sku in self._shelves.expected_skus(shelf)}
            calibration = {sku: values for sku, values in calibration.items() if sku in allowed}
            try:
                self._fusion.catalog.apply_weight_calibration(calibration)
            except ValueError:
                logger.exception("BASELINE_CALIBRATION_INVALID session=%s", state.session_id)
                inventories = {shelf: replace(inventory, valid=False, invalid_reason="backend_calibration_invalid")
                               for shelf, inventory in inventories.items()}
                valid = False
            else:
                for shelf, inventory in inventories.items():
                    shelf_calibration = {sku: calibration[sku] for sku in self._shelves.expected_skus(shelf) if sku in calibration}
                    inventories[shelf] = replace(inventory, weight_calibration=shelf_calibration)
                    for sku in shelf_calibration:
                        product = self._fusion.catalog.get_by_sku(sku)
                        logger.info("PRODUCT_CALIBRATION_APPLIED session=%s shelf=%s sku=%s expected_g=%.2f tolerance_g=%.2f samples=%d",
                                    state.session_id, shelf, sku, product.calibration_mean_g or product.unit_weight_grams,
                                    self._fusion._weight_tolerance(product), product.calibration_sample_count)
        elif valid:
            logger.warning("PRODUCT_CALIBRATION_UNAVAILABLE session=%s source=gateway_catalog", state.session_id)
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

    def _discard_speculations(self) -> None:
        for job in self._speculative_jobs.values():
            job.future.cancel()  # Running jobs cannot be cancelled; results are simply ignored.
        self._speculative_jobs.clear()

    def observe_weight_change(
        self, reading: WeightReading, *, reference_weight_g: float | None,
        minimum_delta_g: float, maximum_delta_g: float, spread_g: float,
        onset: WeightOnset | None = None,
    ) -> None:
        """At most one speculative frame per raw transition, never a cart event."""
        state = self._state
        if (state is None or not state.baseline_valid or state.status not in {"active", "door_open"}
                or reading.shelf_id not in self._active_shelves
                or reference_weight_g is None or not math.isfinite(reading.weight_g)):
            return
        delta = reading.weight_g - reference_weight_g
        existing = self._speculative_jobs.get(reading.shelf_id)
        if existing and onset is not None and existing.onset_id != onset.onset_id:
            existing.future.cancel()
            self._speculative_jobs.pop(reading.shelf_id, None)
            existing = None
        if abs(delta) < minimum_delta_g or abs(delta) > maximum_delta_g:
            if existing:
                existing.future.cancel()
                if onset is not None:
                    # Retain the attempt's tombstone until detector disposal or
                    # settling. Threshold chatter must not re-submit AI forever.
                    existing.compatible = False
                else:
                    self._speculative_jobs.pop(reading.shelf_id, None)
            return
        if existing:
            if (delta * existing.delta_g <= 0 or abs(reference_weight_g - existing.reference_weight_g) > spread_g
                    ):
                existing.compatible = False
                existing.future.cancel()
            existing.delta_g = delta
            return  # Never continuously re-infer a fluctuating transition.
        if any(job.event.shelf_id == reading.shelf_id for job in self._interaction_jobs):
            return
        previous = state.current.get(reading.shelf_id)
        if previous is None:
            return
        self._speculative_jobs[reading.shelf_id] = _SpeculativeJob(
            self._submit_interaction(reading.shelf_id, purpose="interaction", frame_count=self._burst_frames,
                                     onset_id=onset.onset_id if onset else None),
            previous, reference_weight_g, delta,
            onset.started_at_monotonic if onset else time.monotonic(),
            onset.created_at_unix_ms if onset else time.time() * 1000, spread_g,
            onset_id=onset.onset_id if onset else None,
        )
        logger.info("SPECULATIVE_INFERENCE_SUBMITTED session=%s shelf=%s delta_g=%.2f", state.session_id, reading.shelf_id, delta)

    def discard_onset(self, onset_id: str) -> None:
        for shelf, job in list(self._speculative_jobs.items()):
            if job.onset_id == onset_id:
                job.future.cancel()
                del self._speculative_jobs[shelf]

    def _submit_interaction(self, shelf_id: str, *, purpose: str, frame_count: int,
                            onset_id: str | None = None) -> Future[ShelfInventory]:
        # Existing alternate workers keep their three-argument protocol.
        kwargs = {"onset_id": onset_id} if isinstance(self._worker, InferenceWorker) else {}
        return self._worker.submit(shelf_id, purpose=purpose, frame_count=frame_count, **kwargs)

    def submit_weight_event(self, event: WeightEvent) -> None:
        state = self._require_state()
        if not state.baseline_valid or event.shelf_id not in self._active_shelves:
            return
        if event.event_id in self._submitted_weight_ids:
            return
        speculative = self._speculative_jobs.pop(event.shelf_id, None)
        fresh_seconds = self._fusion.config.fusion_time_window_ms / 1000
        reusable = speculative is not None and speculative.compatible and not speculative.future.cancelled() and (
            (event.onset_id == speculative.onset_id)
            and 0 <= event.timestamp_monotonic - speculative.started_at <= fresh_seconds
            and abs(event.before_weight_g - speculative.reference_weight_g) <= speculative.spread_g
            and abs(event.delta_weight_g - speculative.delta_g) <= speculative.spread_g
            and event.delta_weight_g * speculative.delta_g > 0
            and state.current.get(event.shelf_id) == speculative.previous
        )
        if speculative and not reusable:
            speculative.future.cancel()
            logger.info("SPECULATIVE_INFERENCE_DISCARDED event=%s shelf=%s", event.event_id, event.shelf_id)
        self._interaction_jobs.append(
            _InteractionJob(
                event=event,
                future=speculative.future if reusable else self._submit_interaction(
                    event.shelf_id, onset_id=event.onset_id,
                    purpose="interaction",
                    frame_count=self._burst_frames,
                ),
                previous=speculative.previous if reusable else None,
                speculative_started_at=speculative.started_at if reusable else None,
                physical_trigger_at_unix_ms=event.onset_created_at_unix_ms or (speculative.trigger_at_unix_ms if speculative else event.created_at_unix_ms),
            )
        )
        self._submitted_weight_ids.add(event.event_id)
        self._persist()
        if reusable:
            logger.info("SPECULATIVE_INFERENCE_REUSED event=%s shelf=%s", event.event_id, event.shelf_id)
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
        self._discard_speculations()
        state = self._require_state()
        if state.status in {"active", "door_open"}:
            state.status = "door_closed"
            self._persist()

    def poll_interactions(self) -> list[VisionCandidate]:
        state = self._require_state()
        if not self._interaction_jobs:
            return []
        pending: list[_InteractionJob] = []
        blocked_shelves = {record["event"]["shelf_id"] for record in self._awaiting_commit.values()}
        candidates: list[VisionCandidate] = []
        for interaction in self._interaction_jobs:
            event, job = interaction.event, interaction.future
            if interaction.retry_not_before and event.shelf_id not in blocked_shelves:
                if time.monotonic() < interaction.retry_not_before:
                    pending.append(interaction)
                    blocked_shelves.add(event.shelf_id)
                    continue
                try:
                    interaction.future = job = self._submit_interaction(
                        event.shelf_id, onset_id=event.onset_id, purpose="interaction_retry", frame_count=self._retry_frames)
                    logger.info("INTERACTION_RETRY_CAPTURE_STARTED event=%s shelf=%s frames=%d",
                                event.event_id, event.shelf_id, self._retry_frames)
                except Exception as exc:
                    job = interaction.future = Future()
                    job.set_exception(exc)
                interaction.retry_not_before = 0.0
            if (not job.done() and not interaction.retry_not_before
                    and time.monotonic() - event.timestamp_monotonic > self._fusion.config.fusion_time_window_ms / 1000):
                job.cancel()
                job = interaction.future = Future()
                job.set_result(ShelfInventory(event.shelf_id, {}, {}, time.monotonic(),
                                             valid=False, invalid_reason="AI_TIMEOUT", onset_id=event.onset_id))
                interaction.retried = True
                interaction.speculative_started_at = None
            if event.shelf_id in blocked_shelves or not job.done():
                pending.append(interaction)
                blocked_shelves.add(event.shelf_id)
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
            if inventory.shelf_id != event.shelf_id or (inventory.onset_id is not None and inventory.onset_id != event.onset_id):
                inventory = replace(inventory, valid=False, invalid_reason="onset_or_shelf_identity_conflict")
            previous = interaction.previous or state.current.get(event.shelf_id)
            interaction.previous = previous
            if interaction.speculative_started_at is not None:
                captured = inventory.frame_captured_at_monotonic or inventory.captured_at_monotonic
                if (not inventory.valid or captured < interaction.speculative_started_at
                        or time.monotonic() - captured > self._fusion.config.fusion_time_window_ms / 1000):
                    logger.info("SPECULATIVE_INFERENCE_DISCARDED event=%s shelf=%s reason=stale_or_invalid_frame", event.event_id, event.shelf_id)
                    interaction.future = self._submit_interaction(event.shelf_id, onset_id=event.onset_id, purpose="interaction", frame_count=self._burst_frames)
                    interaction.speculative_started_at = None
                    pending.append(interaction)
                    blocked_shelves.add(event.shelf_id)
                    continue
            logger.info(
                "INTERACTION_BURST_RESULT session=%s event=%s shelf=%s valid=%s previous=%s current=%s frames=%s",
                state.session_id, event.event_id, event.shelf_id, inventory.valid,
                previous.counts if previous else None, inventory.counts,
                inventory.frame_sequences,
            )
            candidate = self._candidate_from_inventory(event, previous, inventory)
            candidate = self._isolate_prior_unresolved_delta(candidate, event)
            if interaction.latency_trace is None:
                interaction.latency_trace = {
                    **inventory.latency_trace,
                    "weight_event_created_at_unix_ms": event.created_at_unix_ms,
                    "weight_settled_at_unix_ms": event.created_at_unix_ms,
                    "weight_settled_at_monotonic_ms": event.timestamp_monotonic * 1000,
                    **({"weight_onset_at_unix_ms": event.onset_created_at_unix_ms,
                        "weight_onset_at_monotonic_ms": event.onset_started_at_monotonic * 1000}
                       if event.onset_started_at_monotonic is not None else {}),
                    "physical_trigger_at_unix_ms": interaction.physical_trigger_at_unix_ms or event.created_at_unix_ms,
                    "vision_completed_at_unix_ms": (time.time() + inventory.captured_at_monotonic - time.monotonic()) * 1000,
                }
            candidate = replace(candidate, evidence={
                **candidate.evidence,
                "latency_trace": interaction.latency_trace,
            })
            assessment = self._fusion.assess_bundle(candidate, event)
            if interaction.speculative_started_at is not None and assessment.reason:
                # A partially completed movement/hand occlusion is not a
                # compatible preview. Request the normal fresh stable frame;
                # quantity completion and retry remain available after it.
                logger.info("SPECULATIVE_INFERENCE_DISCARDED event=%s shelf=%s reason=%s",
                            event.event_id, event.shelf_id, assessment.reason)
                interaction.future = self._submit_interaction(event.shelf_id, onset_id=event.onset_id, purpose="interaction", frame_count=self._burst_frames)
                interaction.speculative_started_at = None
                interaction.latency_trace = None
                pending.append(interaction)
                blocked_shelves.add(event.shelf_id)
                continue
            if assessment.reason == "aggregate_weight_mismatch":
                candidate = self._fusion.recover_bundle_quantity(
                    candidate, event, cart_quantity=self._cart_quantity_provider, allow_before_retry=True,
                )
                assessment = self._fusion.assess_bundle(candidate, event)
            if self._retry_enabled and not interaction.retried and assessment.reason:
                logger.info(
                    "INTERACTION_RETRY_SUBMITTED session=%s event=%s shelf=%s reason=%s frames=%s",
                    state.session_id, event.event_id, event.shelf_id, assessment.reason, self._retry_frames,
                )
                try:
                    if self._retry_delay_seconds > 0:
                        # Do not sleep on UART or the persistent EIM worker.
                        # Leave model capacity available to the other shelf;
                        # only this failed interaction needs a fresh retry.
                        interaction.future = Future()
                        interaction.retry_not_before = time.monotonic() + self._retry_delay_seconds
                        logger.info("INTERACTION_RETRY_DEFERRED event=%s shelf=%s delay_ms=%.0f reason=%s",
                                    event.event_id, event.shelf_id, self._retry_delay_seconds * 1000, assessment.reason)
                    else:
                        interaction.future = self._submit_interaction(
                            event.shelf_id, onset_id=event.onset_id, purpose="interaction_retry", frame_count=self._retry_frames,
                        )
                    interaction.retried = True
                    interaction.latency_trace = None
                    pending.append(interaction)
                    blocked_shelves.add(event.shelf_id)
                    continue
                except Exception:
                    logger.exception("Interaction retry could not be submitted | event=%s", event.event_id)
            # Retried candidates remain subject to the same aggregate checks.
            candidate = replace(candidate, evidence={**candidate.evidence, "retried": interaction.retried})
            if assessment.reason is None:
                interaction.latency_trace.setdefault("fusion_confirmed_at_unix_ms", time.time() * 1000)
            candidates.append(candidate)
            self._awaiting_commit[event.event_id] = {
                "event": asdict(event), "previous": previous.to_dict() if previous else None,
                "inventory": inventory.to_dict(), "retried": interaction.retried,
                "physical_trigger_at_unix_ms": interaction.physical_trigger_at_unix_ms,
                "latency_trace": interaction.latency_trace,
            }
            # The next same-shelf candidate must use a ledger-committed
            # reference, not this uncommitted or potentially unresolved image.
            blocked_shelves.add(event.shelf_id)
        self._interaction_jobs = pending
        self._persist()
        return candidates

    def _isolate_prior_unresolved_delta(self, candidate: VisionCandidate, event: WeightEvent) -> VisionCandidate:
        """Do not mistake an unchanged, durable prior discrepancy for a new move.

        Never advance the confirmed reference or resolve the earlier mismatch.
        Only disjoint SKUs with continuous independent weight evidence qualify;
        genuine mixed movements in this transition still fail fusion as before.
        """
        ledger_entries = self._ledger.list_session(self._require_state().session_id)
        owned = [entry.result for entry in ledger_entries
                 if entry.result.evidence.get("weight_event_id") == event.event_id
                 and entry.result.evidence.get("vision")]
        if owned:
            # A crash after ledger commit but before ACK must replay the same
            # normalized/invalid evidence, not turn its raw image into a new
            # permission to reconcile an already rejected physical conflict.
            return replace(candidate, evidence={**candidate.evidence, **owned[-1].evidence["vision"]})
        opposite = dict(candidate.evidence.get("opposite_count_changes") or {})
        changes = dict(candidate.evidence.get("count_changes") or {})
        if not changes or candidate.evidence.get("valid") is not True:
            return candidate
        entries = [entry for entry in ledger_entries
                   if (entry.result.source_shelf or entry.result.destination_shelf) == event.shelf_id
                   and entry.result.evidence.get("vision") and entry.result.evidence.get("weight")]
        if not entries:
            return candidate
        latest = entries[-1].result
        latest_vision, weight = latest.evidence["vision"], latest.evidence["weight"]
        if (latest_vision.get("valid") is not True
                or event.timestamp_monotonic <= latest.timestamp_monotonic
                or weight.get("after_weight_g") is None
                or abs(event.before_weight_g - weight["after_weight_g"]) > 1e-6):
            return candidate
        prior_counts = latest_vision.get("current_counts") or {}
        previous = candidate.evidence.get("previous_counts") or {}
        current = candidate.evidence.get("current_counts") or {}
        isolated = {}
        sources = []
        def confident(scores, sku):
            value = (scores or {}).get(sku, 0)
            return type(value) in {int, float} and math.isfinite(value) and value >= self._fusion.config.min_vision_confidence
        for entry in self._ledger.list_session(self._require_state().session_id, status=FusionStatus.UNRESOLVED):
            prior = entry.result
            vision = prior.evidence.get("vision") or {}
            if ((prior.source_shelf or prior.destination_shelf) != event.shelf_id
                    or prior.evidence.get("reason") != "aggregate_weight_mismatch"
                    or vision.get("valid") is not True or vision.get("opposite_count_changes")):
                continue
            target = changes if prior.action == candidate.action else opposite
            historical = vision.get("count_changes") or {}
            if not historical or any(not confident(prior.evidence.get("label_scores"), sku) for sku in historical):
                # In particular, never use an occluded all-zero image to
                # overrule a later clean baseline-relative observation.
                continue
            if any(previous.get(sku) != prior_counts.get(sku) and current.get(sku) != prior_counts.get(sku)
                   for sku in historical):
                # An uncertain SKU moved again. Its net ledger count cannot be
                # used to hide that fresh change behind another product's mass.
                return replace(candidate, evidence={**candidate.evidence, "valid": False,
                    "invalid_reason": "unresolved_inventory_reference_conflict"})
            if any(
                target.get(sku) != quantity
                or (vision.get("previous_counts") or {}).get(sku) != previous.get(sku)
                or (vision.get("current_counts") or {}).get(sku) != current.get(sku)
                or prior_counts.get(sku) != current.get(sku)
                or not confident(prior.evidence.get("label_scores"), sku)
                or not confident(latest.evidence.get("label_scores"), sku)
                or not confident(candidate.label_scores, sku)
                for sku, quantity in historical.items()
            ):
                continue
            isolated.update(historical)
            sources.append(prior.event_id)
            for sku in historical:
                target.pop(sku)
        # No partial mixed-bundle acceptance, no interaction on an already
        # uncertain SKU, and no cart change if only the old discrepancy remains.
        if not isolated or opposite or not changes:
            return candidate
        if any(prior_counts.get(sku) != previous.get(sku) for sku in changes):
            return candidate
        confidences = candidate.evidence.get("bundle_confidences") or {}
        confidence = min(confidences.get(sku, 0.0) for sku in changes)
        logger.info("INTERACTION_PRIOR_UNRESOLVED_ISOLATED event=%s prior_events=%s shelf=%s historical_changes=%s new_changes=%s",
                    event.event_id, sources, event.shelf_id, isolated, changes)
        return replace(candidate, evidence={**candidate.evidence,
            "count_changes": changes, "opposite_count_changes": {}, "historical_count_changes": isolated,
            "historical_unresolved_event_ids": sources},
            sku_id=next(iter(changes)) if len(changes) == 1 else None,
            stable_label_confidence=confidence)

    def acknowledge_interaction(self, candidate: VisionCandidate) -> None:
        """Discard durable pending evidence only after the ledger owns the result."""
        weight_id = candidate.evidence.get("weight_event_id")
        record = self._awaiting_commit.get(weight_id)
        if record is None:
            return
        owned = [entry.result for entry in self._ledger.list_session(self._require_state().session_id)
                 if entry.result.evidence.get("weight_event_id") == weight_id]
        if not owned:
            logger.warning("VISION_REFERENCE_ACK_DEFERRED event=%s reason=ledger_not_committed", weight_id)
            return
        if any(result.status == FusionStatus.CONFIRMED for result in owned):
            self._rebuild_confirmed_reference(ShelfInventory.from_dict(record["inventory"]))
            logger.info("VISION_REFERENCE_UPDATED event=%s shelf=%s observed=%s accounted=%s",
                        weight_id, record["event"]["shelf_id"], record["inventory"]["counts"],
                        self._require_state().current[record["event"]["shelf_id"]].counts)
        elif not {result.event_id for result in owned}.intersection(
            entry.result.event_id for entry in self._ledger.list_session(self._require_state().session_id, status=FusionStatus.UNRESOLVED)
        ):
            logger.info("VISION_REFERENCE_UNCHANGED event=%s shelf=%s reason=resolved_no_net_change",
                        weight_id, record["event"]["shelf_id"])
        else:
            logger.warning("VISION_REFERENCE_HELD event=%s shelf=%s reason=unresolved counts=%s",
                           weight_id, record["event"]["shelf_id"],
                           self._require_state().current[record["event"]["shelf_id"]].counts)
        self._awaiting_commit.pop(weight_id, None)
        self._persist()

    def _rebuild_confirmed_reference(self, observed: ShelfInventory | None = None) -> None:
        state = self._require_state()
        if not state.baseline_valid:
            return
        confirmed = self._ledger.list_session(state.session_id, status=FusionStatus.CONFIRMED)
        for shelf, baseline in state.baseline.items():
            counts = dict(baseline.counts)
            for entry in confirmed:
                result = entry.result
                if (result.source_shelf or result.destination_shelf) != shelf or not result.sku_id or not result.action:
                    continue
                sign = -1 if result.action == EventAction.PICKUP else 1
                counts[result.sku_id] = counts.get(result.sku_id, 0) + sign * result.quantity
            if any(value < 0 for value in counts.values()):
                # Never clamp contradictory accounting into fabricated stock.
                raise RuntimeError(f"Confirmed ledger exceeds baseline stock for {shelf}; review required")
            snapshot = observed if observed is not None and observed.shelf_id == shelf else state.current.get(shelf, baseline)
            if snapshot.counts != counts:
                logger.info("VISION_REFERENCE_RECOVERED session=%s shelf=%s observed=%s accounted=%s",
                            state.session_id, shelf, snapshot.counts, counts)
            state.current[shelf] = replace(snapshot, counts=counts,
                confidences={**baseline.confidences, **snapshot.confidences}, valid=True, invalid_reason=None)

    def reconcile_interaction(self, candidate: VisionCandidate) -> list[FusionResult]:
        """Pure, bounded realtime catch-up; callers still commit through fusion/ledger.

        Consecutive physical events can share a later camera snapshot. Reuse
        the existing reconciliation validator only when *all* inventory deltas
        are explained by recent real weight evidence. Never accept a partial
        correction from a zero/occluded frame or turn an unmatched weight into
        a confirmed interaction.
        """
        state = self._require_state()
        if candidate.evidence.get("valid") is False:
            return []
        record = self._awaiting_commit.get(candidate.evidence.get("weight_event_id"))
        if record is None:
            return []
        shelf = record["event"]["shelf_id"]
        if any(job.event.shelf_id == shelf for job in self._interaction_jobs):
            return []
        inventory = ShelfInventory.from_dict(record["inventory"])
        if not inventory.valid or any(type(count) is not int or count < 0 for count in inventory.counts.values()):
            return []
        window = self._fusion.config.fusion_time_window_ms / 1000
        ledger_results = [entry.result for entry in self._ledger.list_session(state.session_id)]
        evidence = [result for result in ledger_results if result.status in {FusionStatus.CONFIRMED, FusionStatus.NO_CHANGE}
                    or (result.status == FusionStatus.UNRESOLVED
                        and 0 <= candidate.timestamp_monotonic - result.timestamp_monotonic <= window)]
        if not any(result.status == FusionStatus.UNRESOLVED for result in evidence):
            return []
        reconciler = FinalInventoryReconciler(self._fusion.catalog, self._shelves,
            max_bundle_items=self._fusion.config.max_interaction_bundle_items,
            min_vision_confidence=self._fusion.config.min_vision_confidence,
            fusion_time_window_ms=self._fusion.config.fusion_time_window_ms,
            weight_noise_tolerance_g=self._weight_noise_tolerance_g)
        corrections = reconciler.reconcile(session_id=state.session_id,
            baseline={shelf: state.baseline[shelf]}, final={shelf: inventory}, ledger_results=evidence)
        if not corrections or any(result.status not in {FusionStatus.CONFIRMED, FusionStatus.NO_CHANGE} for result in corrections):
            return []
        logger.info("INTERACTION_RECONCILIATION_READY session=%s shelf=%s corrections=%d",
                    state.session_id, shelf, len(corrections))
        recovered = []
        for result in corrections:
            trace = dict(result.evidence.get("source_evidence", {}).get("latency_trace")
                         or candidate.evidence.get("latency_trace", {}))
            trace.update(candidate.evidence.get("latency_trace", {}))
            trace["vision_completed_at_unix_ms"] = candidate.evidence.get("latency_trace", {}).get(
                "vision_completed_at_unix_ms", time.time() * 1000)
            trace["fusion_confirmed_at_unix_ms"] = time.time() * 1000
            recovered.append(replace(result, evidence={**result.evidence,
                "reason": "realtime_inventory_reconciliation", "mode": "realtime_inventory_reconciliation",
                "latency_trace": trace}))
        return recovered

    def request_final_inventory(self, shelf_ids: set[str] | None = None) -> bool:
        state = self._require_state()
        if self._final_jobs or state.status == "reconciled":
            return False
        selected = set(self._active_shelves) if shelf_ids is None else set(shelf_ids)
        if not selected or not selected.issubset(self._active_shelves):
            return False
        state.status = "final_pending"
        self._persist()
        self._final_jobs = {
            shelf_id: self._worker.submit(
                shelf_id,
                purpose="final",
                frame_count=self._final_frames,
            )
            for shelf_id in self._active_shelves if shelf_id in selected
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
            if self._valid_inventory_set({**state.current, **inventories}, enforce_shelf_mapping=False)
            else "final_invalid"
        )
        self._persist()
        return inventories

    def cancel_final_inventory(self) -> None:
        for job in self._final_jobs.values():
            job.cancel()
        self._final_jobs.clear()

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
        opposite_changes: dict[str, int] = {}
        bundle_confidences: dict[str, float] = {}
        if previous is not None and current.valid:
            all_skus = set(previous.counts) | set(current.counts)
            for candidate_sku in all_skus:
                before = previous.counts.get(candidate_sku, 0)
                after = current.counts.get(candidate_sku, 0)
                directional_change = before - after if action == EventAction.PICKUP else after - before
                if directional_change > 0:
                    changes[candidate_sku] = directional_change
                    bundle_confidences[candidate_sku] = current.confidences.get(
                        candidate_sku, previous.confidences.get(candidate_sku, 0.0)
                    )
                elif directional_change < 0:
                    opposite_changes[candidate_sku] = -directional_change
            if len(changes) == 1:
                sku = next(iter(changes))
            confidence = min(bundle_confidences.values(), default=0.0)
        shelf = event.shelf_id
        logger.info(
            "INTERACTION_BUNDLE_DETECTED session=%s event=%s shelf=%s action=%s items=%s delta_g=%.2f",
            self._require_state().session_id, event.event_id, shelf, action.value, changes, event.delta_weight_g,
        )
        return VisionCandidate(
            candidate_id=str(
                uuid5(
                    NAMESPACE_URL,
                    f"vision-burst|{event.event_id}|{current.frame_sequences}",
                )
            ),
            action=action,
            onset_id=event.onset_id,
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
                "onset_id": event.onset_id,
                "vision_captured_at_monotonic": current.frame_captured_at_monotonic or current.captured_at_monotonic,
                "vision_captured_at_unix_ms": current.latency_trace.get("first_frame_at_unix_ms"),
                "direction": action.value,
                "previous_counts": previous.counts if previous else None,
                "previous_confidences": previous.confidences if previous else None,
                "current_counts": current.counts,
                "count_changes": changes,
                "opposite_count_changes": opposite_changes,
                "bundle_confidences": bundle_confidences,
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
        payload = dict(
            status=state.status,
            baseline=self._encode_inventory_map(state.baseline),
            current=self._encode_inventory_map(state.current),
            final=self._encode_inventory_map(state.final) if state.final else None,
            pending_interactions=[{
                "event": asdict(job.event), "previous": job.previous.to_dict() if job.previous else None,
                "retried": job.retried,
                "physical_trigger_at_unix_ms": job.physical_trigger_at_unix_ms,
                "latency_trace": job.latency_trace,
                "retry_deferred": bool(job.retry_not_before),
            } for job in self._interaction_jobs] + list(self._awaiting_commit.values()),
        )
        encoded = (state.session_id, json.dumps(payload, sort_keys=True, separators=(",", ":")))
        if encoded == getattr(self, "_last_persisted_state", None):
            return  # Pending futures do not change already-durable evidence.
        self._ledger.save_vision_state(state.session_id, **payload)
        self._last_persisted_state = encoded  # Update only after a successful write.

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
