"""Nonblocking close join; weight checks never identify products or reduce carts."""
from __future__ import annotations

from collections import deque
import json
import logging
import math
import statistics
import time
from uuid import uuid4

from models import FusionStatus
from sensor_fusion import SensorFusionEngine

logger = logging.getLogger(__name__)
EDGE_CLOCK_ID = str(uuid4())


class FinalWeightWindow:
    def __init__(self, settings):
        self.settings = settings
        self.samples = deque(maxlen=settings.final_weight_window_size)

    def add(self, at: float, weight: float) -> None:
        if math.isfinite(weight) and (not self.samples or at > self.samples[-1][0]):
            self.samples.append((at, weight))

    def stable(self, now: float) -> float | None:
        if len(self.samples) < self.samples.maxlen:
            return None
        points = list(self.samples)
        elapsed = points[-1][0] - points[0][0]
        if elapsed * 1000 < self.settings.final_weight_min_window_ms or now - points[-1][0] > 1:
            return None
        values = [value for _, value in points]
        if max(values) - min(values) > self.settings.final_weight_max_spread_g:
            return None
        center = statistics.mean(at for at, _ in points)
        average = statistics.mean(values)
        denominator = sum((at - center) ** 2 for at, _ in points)
        slope = sum((at - center) * (value - average) for at, value in points) / denominator
        if abs(slope) > self.settings.final_weight_max_slope_g_per_sec:
            return None
        return round(average, 2)


class CheckoutCoordinator:
    def __init__(self, *, settings, processor, detector, vision, reconciler, backend, catalog):
        self.settings, self.processor, self.detector = settings, processor, detector
        self.vision, self.reconciler, self.backend, self.catalog = vision, reconciler, backend, catalog
        self.ledger = processor.ledger
        self.shelves = settings.active_shelves
        self.session_id = None
        self.door_opened_unix_ms = None
        self.baseline = {}
        self.suspicious = set()
        self.drift_shelves = set()
        self.recovery_required_shelves = set()
        self.abnormal = set()
        self.boundary = None
        self.door_closed_unix_ms = None
        self.lock_confirmed = False
        self.drain_result = None
        self.weight_result = None
        self.final_weights = {}
        self.final_payload = None
        self.ai_started = None
        self.recovery_shelves = set()
        self.trace = {"edge_clock_id": EDGE_CLOCK_ID}
        self.next_snapshot = 0.0
        self.last_sample_sequence = {}

    def stage(self, name: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.trace.setdefault(f"{name}_at_unix_ms", time.time() * 1000)
        self.trace.setdefault(f"{name}_at_monotonic_ms", now * 1000)
        logger.info("CHECKOUT_STAGE session=%s stage=%s at_ms=%.3f monotonic_ms=%.3f edge_clock_id=%s",
                    self.session_id, name, self.trace[f"{name}_at_unix_ms"], now * 1000, EDGE_CLOCK_ID)

    def begin(self, session_id: str, weights: dict) -> None:
        self.session_id = session_id
        self.baseline = {shelf: float(weight) for shelf, weight in weights.items() if math.isfinite(weight)}
        self.persist()

    def persist(self) -> None:
        if self.session_id:
            self.ledger.save_checkout_state(self.session_id, {
                "door_opened_at_unix_ms": self.door_opened_unix_ms,
                "baseline": self.baseline, "suspicious_shelves": sorted(self.suspicious),
                "drift_shelves": sorted(self.drift_shelves),
                "abnormal_events": sorted(self.abnormal), "door_closed_at_unix_ms": self.door_closed_unix_ms,
                "trace": self.trace,
            })

    def restore(self, session_id: str) -> bool:
        self.session_id = session_id
        state = self.ledger.load_checkout_state(session_id) or {}
        self.door_opened_unix_ms = state.get("door_opened_at_unix_ms")
        self.baseline = state.get("baseline", {})
        self.suspicious = set(state.get("suspicious_shelves", []))
        self.drift_shelves = set(state.get("drift_shelves", []))
        self.recovery_required_shelves.update(self.shelves)
        self.abnormal = set(state.get("abnormal_events", []))
        self.trace = state.get("trace", {})
        # Persisted Unix timestamps identify the original close; monotonic
        # readings cannot be compared across a possible OS reboot.
        self.trace = {key: value for key, value in self.trace.items() if not key.endswith("_monotonic_ms")}
        self.trace["edge_clock_id"] = EDGE_CLOCK_ID
        self.final_payload = self.ledger.load_session_final(session_id)
        closed = state.get("door_closed_at_unix_ms")
        if self.final_payload:
            self.boundary = time.monotonic()
            return True
        if closed:
            self.close(session_id, now=time.monotonic(), unix_ms=closed, recovered=True)
            self.trace.pop("door_closed_detected_at_monotonic_ms", None)
            # Timers/samples cannot prove fresh post-reboot state. Reconfirm all
            # branches; persisted pending interaction records still drain.
            self.suspicious.update(self.shelves)
            self.persist()
            return True
        self.suspicious.update(self.shelves)  # Require recovery after an active-session restart.
        self.persist()
        return False

    def expected_weights(self) -> dict[str, float]:
        expected = dict(self.baseline)
        seen = {}
        for result in self.processor.session_results():
            if result.status != FusionStatus.CONFIRMED:
                continue
            shelf = result.source_shelf or result.destination_shelf
            # Bundle children each carry the parent's full signed physical
            # delta; account for that independent measurement exactly once.
            identity = result.evidence.get("weight_event_id") or result.onset_id or result.interaction_group_id or result.event_id
            delta = result.weight_delta_g
            if shelf not in expected or not isinstance(delta, (int, float)) or not math.isfinite(delta):
                self.abnormal.add("INVALID_CONFIRMED_WEIGHT")
                continue
            if identity in seen:
                if seen[identity] != (shelf, delta):
                    self.abnormal.add("CONFLICTING_PHYSICAL_WEIGHT")
                continue
            seen[identity] = (shelf, delta)
            expected[shelf] += delta  # PICKUP negative, RETURN positive.
        return expected

    def tolerance(self, shelf: str) -> float:
        inventory = self.vision.state.baseline.get(shelf) if self.vision and self.vision.state else None
        products = [self.catalog.get_by_sku(sku) for sku in (inventory.counts if inventory else ())]
        products = [product for product in products if product]
        if not products:
            return self.settings.stable_max_spread_g
        # Reuse frozen calibrated tolerances, with the existing sensor spread
        # as a stricter cap. Never widen the fast-path allowance to hide a SKU.
        return min(self.settings.stable_max_spread_g,
                   *(SensorFusionEngine._weight_tolerance(product) for product in products))

    def observe_drift(self, shelf: str, actual: float) -> None:
        before = (set(self.suspicious), set(self.abnormal))
        expected = self.expected_weights().get(shelf)
        if expected is None:
            self.suspicious.add(shelf)
            self.drift_shelves.add(shelf)
        elif abs(expected - actual) > self.tolerance(shelf):
            self.suspicious.add(shelf)
            self.drift_shelves.add(shelf)
        else:
            if shelf not in self.recovery_required_shelves:
                self.suspicious.discard(shelf)
            self.drift_shelves.discard(shelf)
        if before != (self.suspicious, self.abnormal):
            self.persist()

    def close(self, session_id: str, *, now: float, unix_ms: float | None = None, recovered: bool = False) -> None:
        if self.boundary is not None:
            return
        self.session_id = session_id
        self.boundary = now
        self.door_closed_unix_ms = time.time() * 1000 if unix_ms is None else unix_ms
        self.windows = {shelf: FinalWeightWindow(self.settings) for shelf in self.shelves}
        for stage in ("close_recovered" if recovered else "door_closed_detected", "lock_started", "drain_started", "final_weight_started"):
            self.stage(stage, now)
        self.persist()

    def observe_final_weight(self, shelf: str, at: float, weight: float, *, sample_sequence: int | None = None) -> None:
        if self.boundary is not None and not self.final_payload and at > self.boundary:
            if sample_sequence is not None:
                prior = self.last_sample_sequence.get(shelf)
                if prior is not None and not 0 < ((sample_sequence - prior) & 0xFFFFFFFF) < 0x80000000:
                    return
                self.last_sample_sequence[shelf] = sample_sequence
            self.windows[shelf].add(at, weight)
            stable = self.windows[shelf].stable(at)
            reference = self.detector.reference_weight(shelf)
            if (stable is not None and reference is not None and self.detector.active_onset(shelf) is None
                    and abs(stable - reference) >= self.detector.config.minimum_delta_g):
                self.mark_abnormal("POST_CLOSE_INTERACTION")

    def confirm_lock(self, *, door_closed: bool) -> None:
        if self.boundary is not None and door_closed and not self.lock_confirmed:
            self.lock_confirmed = True
            if self.final_payload is not None:
                return
            self.stage("lock_confirmed")
            self.backend.send_device_event(event_type="checkout_started", session_id=self.session_id,
                correlation_id=f"{self.session_id}:checkout", idempotency_key=f"{self.session_id}:checkout",
                payload_json={"door_closed_at_unix_ms": self.door_closed_unix_ms, "lock_confirmed": True,
                              "trace": self.trace})
            self.stage("checkout_started_queued")
            self.backend.wake_outbox()

    def mark_abnormal(self, reason: str) -> None:
        if reason not in self.abnormal:
            self.abnormal.add(reason)
            self.persist()

    def advance(self, now: float) -> dict | None:
        if self.boundary is None:
            return None
        if self.final_payload:
            return self.final_payload
        active_ids = {onset.onset_id for shelf in self.shelves
                      if (onset := self.detector.active_onset(shelf)) is not None}
        if self.vision:
            self.vision.discard_inactive_speculations(active_ids)
        pending = (self.detector.has_active_onsets or self.processor.has_pending_evidence
                   or bool(self.vision and (self.vision.has_pending_interactions or self.vision.pending_shelves)))
        if self.drain_result is None:
            if not pending:
                self.drain_result = "DRAINED"
                self.stage("drain_completed", now)
            elif (now - self.boundary) * 1000 >= self.settings.final_drain_timeout_ms:
                self.drain_result = "DRAIN_TIMEOUT"
        # Recheck the windows at decision time, not just when they first became
        # stable. A later mechanical disturbance invalidates previous readiness.
        self.final_weights = {shelf: weight for shelf, window in self.windows.items()
                              if (weight := window.stable(now)) is not None}
        if len(self.final_weights) == len(self.shelves):
            if self.weight_result is None:
                self.stage("final_weight_stable", now)
            self.weight_result = "STABLE"
        else:
            self.weight_result = None
            if (now - self.boundary) * 1000 >= self.settings.final_weight_timeout_ms:
                self.weight_result = "WEIGHT_TIMEOUT"
        lock_done = self.lock_confirmed or (now - self.boundary) * 1000 >= self.settings.final_lock_timeout_ms
        if not lock_done or self.drain_result is None or self.weight_result is None:
            return None
        hard = set(self.abnormal)
        if not self.lock_confirmed: hard.add("LOCK_UNKNOWN")
        if self.drain_result != "DRAINED": hard.add(self.drain_result)
        if self.weight_result != "STABLE": hard.add(self.weight_result)
        if set(self.baseline) != set(self.shelves): hard.add("BASELINE_WEIGHT_UNAVAILABLE")
        if not self.vision or not self.vision.state or not self.vision.state.baseline_valid:
            hard.add("BASELINE_VISION_UNAVAILABLE")
        if hard:
            return self.commit("REVIEW_REQUIRED", sorted(hard))
        expected = self.expected_weights()
        if self.abnormal:
            return self.commit("REVIEW_REQUIRED", sorted(self.abnormal))
        mismatch = {shelf for shelf in self.shelves if abs(expected[shelf] - self.final_weights[shelf]) > self.tolerance(shelf)}
        # Pre-close evidence can finish draining after the boundary. Once the
        # CONFIRMED ledger projection explains the final measured weight, an
        # ordinary movement's transient drift is resolved. Restart/security
        # suspicion is not cleared by weight matching alone.
        explained = self.drift_shelves - mismatch - self.recovery_required_shelves
        if explained:
            self.suspicious.difference_update(explained)
            self.drift_shelves.difference_update(explained)
            self.persist()
        unresolved = self.ledger.list_session(self.session_id, status=FusionStatus.UNRESOLVED)
        implicated = {entry.result.source_shelf or entry.result.destination_shelf for entry in unresolved}
        if None in implicated:
            return self.commit("REVIEW_REQUIRED", ["UNSCOPED_UNRESOLVED_EVIDENCE"])
        affected = mismatch | self.suspicious | implicated
        if not affected and not pending:
            self.stage("fast_final_decided", now)
            return self.commit("FAST_FINAL", [])
        if self.ai_started is None:
            if self.reconciler is None:
                return self.commit("REVIEW_REQUIRED", ["FINAL_RECONCILER_UNAVAILABLE"])
            self.ai_started = now
            self.recovery_shelves = affected
            if not self.vision.request_final_inventory(affected):
                return self.commit("REVIEW_REQUIRED", ["FINAL_AI_UNAVAILABLE"])
            self.stage("final_ai_started", now)
        if (now - self.ai_started) * 1000 >= self.settings.final_ai_deadline_ms:
            self.vision.cancel_final_inventory()
            return self.commit("REVIEW_REQUIRED", ["AI_TIMEOUT"])
        inventories = self.vision.poll_final_inventory()
        if inventories is None:
            return None
        self.stage("final_ai_completed", now)
        if any(not inventory.valid or (inventory.frame_captured_at_monotonic or inventory.captured_at_monotonic) <= self.boundary
               for inventory in inventories.values()):
            return self.commit("REVIEW_REQUIRED", ["FINAL_VISION_INVALID_OR_STALE"])
        # The reconciler prunes SKU/quantity combinations using the independent
        # unresolved signed weight, then requires unique vision-compatible evidence.
        results = self.reconciler.reconcile(session_id=self.session_id,
            baseline={shelf: self.vision.state.baseline[shelf] for shelf in self.recovery_shelves},
            final=inventories, ledger_results=self.processor.session_results())
        self.processor.commit_reconciliation(results)
        self.stage("reconciliation_completed", now)
        expected = self.expected_weights()
        if (self.ledger.list_session(self.session_id, status=FusionStatus.UNRESOLVED)
                or any(abs(expected[shelf] - self.final_weights[shelf]) > self.tolerance(shelf) for shelf in self.shelves)):
            return self.commit("REVIEW_REQUIRED", ["AMBIGUOUS_OR_WEIGHT_CONFLICT"])
        self.suspicious.difference_update(self.recovery_shelves)
        self.drift_shelves.difference_update(self.recovery_shelves)
        self.recovery_required_shelves.difference_update(self.recovery_shelves)
        self.vision.mark_reconciled()
        return self.commit("RECOVERED_FINAL", [])

    def commit(self, status: str, reasons: list[str]) -> dict:
        entries = self.ledger.list_session(self.session_id, status=FusionStatus.CONFIRMED)
        events = [entry.result.event_id for entry in entries]
        version = len({entry.result.interaction_group_id or entry.result.event_id for entry in entries})
        self.stage("final_outbox_queued")
        payload = {"session_id": self.session_id, "final_event_id": f"{self.session_id}:final",
            "final_status": status, "reconcile_status": "RESOLVED" if status != "REVIEW_REQUIRED" else "REVIEW_REQUIRED",
            "cart_version": version, "last_interaction_sequence": len(events),
            "last_interaction_event_id": events[-1] if events else None, "interaction_event_ids": events,
            "final_items": sorted(self.processor.cart.snapshot(), key=lambda item: item["sku"]),
            "expected_weight_per_shelf": self.expected_weights(), "actual_final_weight_per_shelf": self.final_weights,
            "suspicious_shelves": sorted(self.suspicious), "abnormal_events": sorted(self.abnormal),
            "reasons": reasons, "door_closed_at_unix_ms": self.door_closed_unix_ms,
            "lock_confirmed": self.lock_confirmed, "trace": dict(self.trace)}
        self.final_payload = self.ledger.commit_session_final(self.session_id, payload,
            outbox_writer=self.backend.persist_session_final_outbox)
        self.stage("session_final_committed")
        self.backend.wake_outbox()
        logger.info("CHECKOUT_DECISION session=%s result=%s reasons=%s physical_ready=%s session_ready=false",
                    self.session_id, status, reasons, self.lock_confirmed)
        logger.info("CHECKOUT_RECORD %s", json.dumps({"session_id": self.session_id, **self.trace}, sort_keys=True))
        return self.final_payload
