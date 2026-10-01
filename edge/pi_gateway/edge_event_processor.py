from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from event_ledger import EventLedger
from models import FusionResult, FusionStatus, VisionCandidate, WeightEvent
from sensor_fusion import SensorFusionEngine
from temp_cart import TempCart, TempCartReducer


logger = logging.getLogger(__name__)


@dataclass
class EdgeMetrics:
    vision_candidates: int = 0
    weight_events: int = 0
    confirmed_events: int = 0
    unresolved_events: int = 0
    wrong_shelf_events: int = 0
    backend_sync_failures: int = 0


class EdgeEventProcessor:
    """Owns the FUSION -> LEDGER -> REDUCER ordering for one active session."""

    def __init__(
        self,
        *,
        fusion: SensorFusionEngine,
        ledger: EventLedger,
        reducer: TempCartReducer,
        on_confirmed: Callable[[str, FusionResult], bool] | None = None,
    ) -> None:
        self._fusion = fusion
        self._ledger = ledger
        self._reducer = reducer
        self._on_confirmed = on_confirmed
        self._session_id: str | None = None
        self._cart = TempCart()
        self.metrics = EdgeMetrics()

    @property
    def cart(self) -> TempCart:
        return self._cart

    def start_session(self, session_id: str) -> TempCart:
        self._session_id = session_id
        self._fusion.reset_pending(processed_results=[
            entry.result for entry in self._ledger.list_session(session_id)
        ])
        confirmed = [
            entry.result
            for entry in self._ledger.list_session(
                session_id, status=FusionStatus.CONFIRMED
            )
        ]
        self._cart = self._reducer.rebuild(confirmed)
        unresolved_count = len(
            self._ledger.list_session(session_id, status=FusionStatus.UNRESOLVED)
        )
        for _ in range(unresolved_count):
            self._cart.increment_uncertain()
        logger.info(
            "EVENT_LEDGER_REPLAY session=%s confirmed=%d unresolved=%d cart_quantity=%d",
            session_id,
            len(confirmed),
            unresolved_count,
            self._cart.total_quantity,
        )
        self._enqueue_pending(session_id)
        return self._cart

    def end_session(self) -> None:
        self._session_id = None
        self._fusion.reset_pending()
        self._cart = TempCart()

    def handle_vision(self, candidate: VisionCandidate) -> list[FusionResult]:
        self.metrics.vision_candidates += 1
        logger.info(
            "VISION_CANDIDATE id=%s action=%s track=%d sku=%s confidence=%.3f "
            "source=%s destination=%s trajectory=%s",
            candidate.candidate_id,
            candidate.action.value,
            candidate.track_id,
            candidate.sku_id,
            candidate.stable_label_confidence,
            candidate.source_shelf,
            candidate.destination_shelf,
            list(candidate.trajectory),
        )
        return self._commit(self._fusion.ingest_vision(candidate))

    def handle_weight(self, event: WeightEvent) -> list[FusionResult]:
        self.metrics.weight_events += 1
        return self._commit(self._fusion.ingest_weight(event))

    def expire(self, now_monotonic: float | None = None) -> list[FusionResult]:
        return self._commit(self._fusion.expire(now_monotonic or time.monotonic()))

    def commit_reconciliation(self, results: list[FusionResult]) -> list[FusionResult]:
        return self._commit(results)

    def session_results(self) -> list[FusionResult]:
        if self._session_id is None:
            return []
        return [entry.result for entry in self._ledger.list_session(self._session_id)]

    def _commit(self, results: list[FusionResult]) -> list[FusionResult]:
        session_id = self._session_id
        if session_id is None:
            return []
        committed: list[FusionResult] = []
        for result in results:
            if not self._ledger.append(session_id, result):
                logger.info("EVENT_LEDGER duplicate_ignored event_id=%s", result.event_id)
                continue
            committed.append(result)
            if result.status == FusionStatus.UNRESOLVED:
                self.metrics.unresolved_events += 1
                self._cart.increment_uncertain()
                logger.warning("EVENT_LEDGER unresolved event_id=%s", result.event_id)
                continue

            self.metrics.confirmed_events += 1
            resolved_event_id = result.evidence.get("resolves_unresolved_event_id")
            if resolved_event_id:
                self._ledger.mark_unresolved_resolved(
                    str(resolved_event_id), result.event_id
                )
                self._cart.decrement_uncertain()
            if result.placement_status.value == "WRONG_SHELF":
                self.metrics.wrong_shelf_events += 1
            applied = self._reducer.apply_event(self._cart, result)
            logger.info(
                "TEMP_CART_LOCAL_UPDATED event_id=%s action=%s sku=%s applied=%s quantity=%d",
                result.event_id,
                result.action.value if result.action else None,
                result.sku_id,
                applied,
                self._cart.quantity_of(result.sku_id or ""),
            )
            if self._on_confirmed is not None:
                if self._on_confirmed(session_id, result):
                    # The durable HTTP queue now owns retries; the ledger remains
                    # the local business-event source of truth.
                    self._ledger.mark_queued(result.event_id)
                else:
                    self.metrics.backend_sync_failures += 1
        return committed

    def _enqueue_pending(self, session_id: str) -> None:
        if self._on_confirmed is None:
            return
        for entry in self._ledger.list_pending_confirmed_for_session(session_id):
            if self._on_confirmed(session_id, entry.result):
                self._ledger.mark_queued(entry.result.event_id)
                logger.info(
                    "BACKEND_SYNC recovered event_id=%s session=%s",
                    entry.result.event_id,
                    session_id,
                )
            else:
                self.metrics.backend_sync_failures += 1
                break
