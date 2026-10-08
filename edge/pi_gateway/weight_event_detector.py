from __future__ import annotations

import logging
import statistics
import math
from collections import deque
from dataclasses import dataclass, field
from uuid import uuid4

from models import EventAction, WeightEvent, WeightOnset, WeightReading


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WeightEventDetectorConfig:
    stable_window_size: int = 5
    stable_max_spread_g: float = 6.0
    settling_time_ms: int = 500
    minimum_delta_g: float = 20.0
    maximum_delta_g: float = 3000.0
    cooldown_ms: int = 500
    onset_timeout_ms: int = 10000


@dataclass
class _ShelfState:
    samples: deque[tuple[float, float]]
    reference_weight_g: float | None = None
    current_stable_weight_g: float | None = None
    pending_weight_g: float | None = None
    pending_since: float | None = None
    last_event_at: float = float("-inf")
    event_sequence: int = 0
    is_stable: bool = False
    onset: WeightOnset | None = None
    latest_delta_g: float = 0.0
    timed_out: bool = False


class WeightEventDetector:
    """Turns independent shelf telemetry into stable transitions without SKU inference."""

    def __init__(self, config: WeightEventDetectorConfig) -> None:
        if config.stable_window_size < 2:
            raise ValueError("stable_window_size must be at least 2")
        if config.onset_timeout_ms <= 0:
            raise ValueError("onset_timeout_ms must be positive")
        self.config = config
        self._states: dict[str, _ShelfState] = {}

    @property
    def has_active_onsets(self) -> bool:
        return any(state.onset is not None or state.timed_out for state in self._states.values())

    def observe_onset(self, reading: WeightReading) -> WeightOnset | None:
        state = self._states.setdefault(reading.shelf_id, self._new_state())
        if not math.isfinite(reading.weight_g) or state.reference_weight_g is None:
            return None
        state.latest_delta_g = reading.weight_g - state.reference_weight_g
        if state.timed_out:
            return None
        if state.onset is None and (
            self.config.minimum_delta_g <= abs(state.latest_delta_g) <= self.config.maximum_delta_g
        ):
            state.onset = WeightOnset(
                onset_id=f"onset-{uuid4().hex}", shelf_id=reading.shelf_id,
                direction=EventAction.PICKUP if state.latest_delta_g < 0 else EventAction.RETURN,
                reference_weight_g=state.reference_weight_g, observed_delta_g=state.latest_delta_g,
                started_at_monotonic=reading.timestamp_monotonic,
            )
            logger.info("WEIGHT_ONSET onset=%s shelf=%s direction=%s delta_g=%.2f",
                        state.onset.onset_id, reading.shelf_id, state.onset.direction.value, state.latest_delta_g)
            logger.info("LATENCY_STAGE onset=%s stage=weight_onset at_ms=%.3f monotonic_ms=%.3f",
                        state.onset.onset_id, state.onset.created_at_unix_ms, reading.timestamp_monotonic * 1000)
        return state.onset

    def expire_onsets(self, now_monotonic: float) -> list[WeightOnset]:
        expired = []
        for state in self._states.values():
            onset = state.onset
            if onset and (now_monotonic - onset.started_at_monotonic) * 1000 >= self.config.onset_timeout_ms:
                # A transition that returned to its reference is a discarded
                # attempt. A remaining physical delta requires review.
                if abs(state.latest_delta_g) >= self.config.minimum_delta_g:
                    expired.append(onset)
                state.onset = None
                state.timed_out = True
                state.pending_weight_g = None
                state.pending_since = None
        return expired

    def reset(self, initial_weights: dict[str, float] | None = None) -> None:
        self._states.clear()
        for shelf_id, weight_g in (initial_weights or {}).items():
            state = self._new_state()
            state.reference_weight_g = weight_g
            state.current_stable_weight_g = weight_g
            state.is_stable = True
            self._states[shelf_id] = state

    def process(self, reading: WeightReading, *, baseline_only: bool = False, allow_new_onset: bool = True) -> WeightEvent | None:
        if not math.isfinite(reading.weight_g):
            return None
        state = self._states.setdefault(reading.shelf_id, self._new_state())
        if not baseline_only and allow_new_onset:
            self.observe_onset(reading)
        state.samples.append((reading.timestamp_monotonic, reading.weight_g))
        stable_weight = self._stable_weight(state)
        if stable_weight is None:
            state.is_stable = False
            return None

        state.is_stable = True
        state.current_stable_weight_g = stable_weight
        if baseline_only:
            # Pre-unlock samples establish only a proven load-cell reference.
            # The same complete window/spread checks apply, but no interaction
            # attempt, cooldown, event ID, or commerce delta is generated.
            state.reference_weight_g = stable_weight
            state.pending_weight_g = None
            state.pending_since = None
            state.onset = None
            state.timed_out = False
            return None
        if state.timed_out:
            # Account for the timed-out movement once, without later emitting
            # a second commerce event for the same delta.
            state.reference_weight_g = stable_weight
            state.timed_out = False
            return None
        if state.reference_weight_g is None:
            state.reference_weight_g = stable_weight
            state.pending_weight_g = None
            state.pending_since = None
            logger.info(
                "WEIGHT_BASELINE shelf=%s weight_g=%.2f",
                reading.shelf_id,
                stable_weight,
            )
            return None

        delta = stable_weight - state.reference_weight_g
        if not allow_new_onset and state.onset is None:
            return None  # Only attempts already present at physical close may drain.
        if abs(delta) < self.config.minimum_delta_g:
            if abs(state.latest_delta_g) < self.config.minimum_delta_g:
                state.onset = None
            state.pending_weight_g = None
            state.pending_since = None
            return None

        if abs(delta) > self.config.maximum_delta_g:
            logger.warning(
                "WEIGHT_TRANSITION_REJECTED shelf=%s delta_g=%.2f reason=above_maximum",
                reading.shelf_id,
                delta,
            )
            state.reference_weight_g = stable_weight
            state.onset = None
            state.pending_weight_g = None
            state.pending_since = None
            return None

        if (
            state.pending_weight_g is None
            or abs(stable_weight - state.pending_weight_g) > self.config.stable_max_spread_g
        ):
            state.pending_weight_g = stable_weight
            state.pending_since = reading.timestamp_monotonic
            return None

        assert state.pending_since is not None
        settled_ms = (reading.timestamp_monotonic - state.pending_since) * 1000.0
        if settled_ms < self.config.settling_time_ms:
            return None
        if (reading.timestamp_monotonic - state.last_event_at) * 1000.0 < self.config.cooldown_ms:
            return None

        before = state.reference_weight_g
        after = stable_weight
        delta = after - before
        state.reference_weight_g = after
        state.pending_weight_g = None
        state.pending_since = None
        state.last_event_at = reading.timestamp_monotonic
        state.event_sequence += 1
        onset = state.onset
        state.onset = None
        event = WeightEvent(
            event_id=f"weight-{reading.shelf_id}-{state.event_sequence}-{uuid4().hex[:12]}",
            shelf_id=reading.shelf_id,
            before_weight_g=round(before, 2),
            after_weight_g=round(after, 2),
            delta_weight_g=round(delta, 2),
            timestamp_monotonic=reading.timestamp_monotonic,
            sample_count=len(state.samples),
            onset_id=onset.onset_id if onset else None,
            onset_started_at_monotonic=onset.started_at_monotonic if onset else None,
            onset_created_at_unix_ms=onset.created_at_unix_ms if onset else None,
        )
        logger.info(
            "WEIGHT_EVENT id=%s shelf=%s before_g=%.2f after_g=%.2f delta_g=%.2f",
            event.event_id,
            event.shelf_id,
            event.before_weight_g,
            event.after_weight_g,
            event.delta_weight_g,
        )
        logger.info("LATENCY_STAGE event=%s stage=weight_event_created at_ms=%.3f",
                    event.event_id, event.created_at_unix_ms)
        logger.info("LATENCY_STAGE onset=%s event=%s stage=weight_settled at_ms=%.3f monotonic_ms=%.3f",
                    event.onset_id, event.event_id, event.created_at_unix_ms, reading.timestamp_monotonic * 1000)
        return event

    def reference_weight(self, shelf_id: str) -> float | None:
        state = self._states.get(shelf_id)
        return state.reference_weight_g if state else None

    def active_onset(self, shelf_id: str) -> WeightOnset | None:
        state = self._states.get(shelf_id)
        return state.onset if state else None

    def stable_weight(self, shelf_id: str) -> float | None:
        state = self._states.get(shelf_id)
        return state.current_stable_weight_g if state else None

    def is_stable(self, shelf_id: str) -> bool:
        state = self._states.get(shelf_id)
        return state.is_stable if state else False

    def _new_state(self) -> _ShelfState:
        return _ShelfState(samples=deque(maxlen=self.config.stable_window_size))

    def _stable_weight(self, state: _ShelfState) -> float | None:
        if len(state.samples) < self.config.stable_window_size:
            return None
        values = [value for _, value in state.samples]
        if max(values) - min(values) > self.config.stable_max_spread_g:
            return None
        return round(float(statistics.median(values)), 2)
