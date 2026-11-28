from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import NAMESPACE_URL, uuid5

from event_ledger import EventLedger
from models import EventAction, FusionResult, FusionStatus, VisionCandidate, WeightEvent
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
        atomic_outbox_writer=None,
        wake_outbox: Callable[[], None] | None = None,
    ) -> None:
        self._fusion = fusion
        self._ledger = ledger
        self._reducer = reducer
        self._on_confirmed = on_confirmed
        self._atomic_outbox_writer = atomic_outbox_writer
        self._wake_outbox = wake_outbox
        self._session_id: str | None = None
        self._cart = TempCart()
        self.metrics = EdgeMetrics()

    @property
    def cart(self) -> TempCart:
        return self._cart

    @property
    def ledger(self) -> EventLedger:
        return self._ledger

    @property
    def has_pending_evidence(self) -> bool:
        return self._fusion.has_pending_evidence

    def start_session(self, session_id: str) -> TempCart:
        if self._ledger.session_reset_blocked(session_id):
            raise RuntimeError("Cannot restore a reset session")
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

    def handle_weight_timeout(self, onset) -> list[FusionResult]:
        return self._commit([self._fusion.weight_timeout(onset)])

    def expire(self, now_monotonic: float | None = None) -> list[FusionResult]:
        return self._commit(self._fusion.expire(now_monotonic or time.monotonic()))

    def commit_reconciliation(self, results: list[FusionResult]) -> list[FusionResult]:
        return self._commit(results)

    def session_results(self) -> list[FusionResult]:
        if self._session_id is None:
            return []
        return [entry.result for entry in self._ledger.list_session(self._session_id)]

    def prepare_cart_delivery(self) -> bool:
        """Do not enqueue a snapshot ahead of children still owned by the ledger."""
        if self._session_id is None or self._on_confirmed is None:
            return True
        self._enqueue_pending(self._session_id)
        return not self._ledger.list_pending_confirmed_for_session(self._session_id, limit=1)

    def _commit(self, results: list[FusionResult]) -> list[FusionResult]:
        session_id = self._session_id
        if session_id is None:
            return []
        existing = {entry.result.event_id for entry in self._ledger.list_session(session_id)}
        fresh = [result for result in results if result.event_id not in existing]
        if not fresh:
            return []
        # Reject an entire return bundle if even one SKU would underflow. Do
        # not persist/queue a partially applied set of confirmed return children.
        groups: dict[str, list[FusionResult]] = {}
        for result in fresh:
            groups.setdefault(result.interaction_group_id or result.event_id, []).append(result)
        checked = []
        projected = {item.sku: item.quantity for item in self._cart.items()}
        for group, children in groups.items():
            if any(
                child.status == FusionStatus.CONFIRMED and child.action == EventAction.RETURN
                and projected.get(child.sku_id or "", 0) < child.quantity
                for child in children
            ):
                first = children[0]
                checked.append(replace(
                    first, event_id=str(uuid5(NAMESPACE_URL, f"return-underflow|{group}")),
                    status=FusionStatus.UNRESOLVED, sku_id=None, quantity=1,
                    evidence={**first.evidence, "reason": "return_quantity_exceeds_cart_quantity"},
                ))
                logger.warning("FUSION status=UNRESOLVED group=%s reason=return_quantity_exceeds_cart_quantity", group)
            else:
                checked.extend(children)
                for child in children:
                    if child.status == FusionStatus.CONFIRMED and child.sku_id:
                        projected[child.sku_id] = projected.get(child.sku_id, 0) + child.quantity * (1 if child.action == EventAction.PICKUP else -1)
        unresolved_before = {entry.result.event_id for entry in self._ledger.list_session(session_id, status=FusionStatus.UNRESOLVED)}
        stamped = []
        for result in checked:
            trace = dict(result.evidence.get("latency_trace") or {})
            if result.status == FusionStatus.CONFIRMED:
                trace.setdefault("fusion_confirmed_at_unix_ms", time.time() * 1000)
                if result.onset_id is not None:
                    trace.setdefault("fusion_confirmed_at_monotonic_ms", time.monotonic() * 1000)
                logger.info("LATENCY_STAGE onset=%s event=%s stage=fusion_confirmed at_ms=%.3f monotonic_ms=%.3f",
                            result.onset_id, result.event_id, trace["fusion_confirmed_at_unix_ms"], trace.get("fusion_confirmed_at_monotonic_ms", time.monotonic() * 1000))
                result = replace(result, evidence={**result.evidence, "latency_trace": trace})
            stamped.append(result)
        committed = self._ledger.append_many(session_id, stamped, outbox_writer=self._atomic_outbox_writer)
        if committed and self._atomic_outbox_writer is not None and self._wake_outbox:
            self._wake_outbox()
        resolved = set()
        # All children are durable before the first local mutation or HTTP
        # enqueue. The controller forces one snapshot after this whole call.
        for result in committed:
            if result.status == FusionStatus.NO_CHANGE:
                for event_id in result.evidence.get("resolves_unresolved_event_ids", []):
                    if event_id in unresolved_before and event_id not in resolved:
                        resolved.add(event_id)
                        self._cart.decrement_uncertain()
                logger.info("INTERACTION_NO_NET_CHANGE_RESOLVED event=%s sources=%s quantity=%d",
                            result.event_id, result.evidence.get("resolves_unresolved_event_ids"), self._cart.total_quantity)
                continue  # No reducer call, product event, price, or payment.
            if result.status == FusionStatus.UNRESOLVED:
                self.metrics.unresolved_events += 1
                self._cart.increment_uncertain()
                logger.warning("EVENT_LEDGER unresolved event_id=%s", result.event_id)
                continue

            self.metrics.confirmed_events += 1
            resolved_event_id = result.evidence.get("resolves_unresolved_event_id")
            if resolved_event_id in unresolved_before and resolved_event_id not in resolved:
                resolved.add(resolved_event_id)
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
            if self._on_confirmed is not None and self._atomic_outbox_writer is None:
                if self._on_confirmed(session_id, self._delivery_result(result)):
                    # The durable HTTP queue now owns retries; the ledger remains
                    # the local business-event source of truth.
                    self._ledger.mark_queued(result.event_id)
                else:
                    self.metrics.backend_sync_failures += 1
        for group, children in groups.items():
            if any(child.interaction_group_id for child in children) and any(
                event.interaction_group_id == group and event.status == FusionStatus.CONFIRMED for event in committed
            ):
                logger.info(
                    "TEMP_CART_BUNDLE_UPDATED group=%s items=%s total_quantity=%d",
                    group, self._cart.snapshot(), self._cart.total_quantity,
                )
        return committed

    def _delivery_result(self, result: FusionResult) -> FusionResult:
        return replace(result, evidence={**result.evidence, "latency_trace": {
            **(result.evidence.get("latency_trace") or {}), **self._ledger.commit_trace(result.event_id),
        }})

    def recover_pending_delivery(self) -> None:
        # Replay all sessions in ledger order, including power loss before the
        # active-session pointer was saved. Outbox IDs deduplicate transfers.
        if self._on_confirmed is not None:
            for entry in self._ledger.list_pending_confirmed(limit=1000000):
                if not self._on_confirmed(entry.session_id, self._delivery_result(entry.result)):
                    break
                self._ledger.mark_queued(entry.result.event_id)

    def _enqueue_pending(self, session_id: str) -> None:
        if self._on_confirmed is None:
            return
        for entry in self._ledger.list_pending_confirmed_for_session(session_id):
            if self._on_confirmed(session_id, self._delivery_result(entry.result)):
                self._ledger.mark_queued(entry.result.event_id)
                logger.info(
                    "BACKEND_SYNC recovered event_id=%s session=%s",
                    entry.result.event_id,
                    session_id,
                )
            else:
                self.metrics.backend_sync_failures += 1
                break
