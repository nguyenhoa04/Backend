from __future__ import annotations

import logging
import statistics
import math
from collections import deque
from dataclasses import dataclass, field
from uuid import uuid4

from models import WeightEvent, WeightReading


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WeightEventDetectorConfig:
    stable_window_size: int = 5
    stable_max_spread_g: float = 6.0
    settling_time_ms: int = 500
    minimum_delta_g: float = 20.0
    maximum_delta_g: float = 3000.0
    cooldown_ms: int = 500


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


class WeightEventDetector:
    """Turns independent shelf telemetry into stable transitions without SKU inference."""

    def __init__(self, config: WeightEventDetectorConfig) -> None:
        if config.stable_window_size < 2:
            raise ValueError("stable_window_size must be at least 2")
        self.config = config
        self._states: dict[str, _ShelfState] = {}

    def reset(self, initial_weights: dict[str, float] | None = None) -> None:
        self._states.clear()
        for shelf_id, weight_g in (initial_weights or {}).items():
            state = self._new_state()
            state.reference_weight_g = weight_g
            state.current_stable_weight_g = weight_g
            state.is_stable = True
            self._states[shelf_id] = state

    def process(self, reading: WeightReading) -> WeightEvent | None:
        if not math.isfinite(reading.weight_g):
            return None
        state = self._states.setdefault(reading.shelf_id, self._new_state())
        state.samples.append((reading.timestamp_monotonic, reading.weight_g))
        stable_weight = self._stable_weight(state)
        if stable_weight is None:
            state.is_stable = False
            return None

        state.is_stable = True
        state.current_stable_weight_g = stable_weight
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
        if abs(delta) < self.config.minimum_delta_g:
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
        event = WeightEvent(
            event_id=f"weight-{reading.shelf_id}-{state.event_sequence}-{uuid4().hex[:12]}",
            shelf_id=reading.shelf_id,
            before_weight_g=round(before, 2),
            after_weight_g=round(after, 2),
            delta_weight_g=round(delta, 2),
            timestamp_monotonic=reading.timestamp_monotonic,
            sample_count=len(state.samples),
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
        return event

    def reference_weight(self, shelf_id: str) -> float | None:
        state = self._states.get(shelf_id)
        return state.reference_weight_g if state else None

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
