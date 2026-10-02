from __future__ import annotations

from collections import Counter
import math
from uuid import NAMESPACE_URL, uuid5

from models import (
    EventAction,
    FusionResult,
    FusionStatus,
    PlacementStatus,
    ShelfInventory,
)
from product_catalog import ProductCatalog
from sensor_fusion import SensorFusionEngine
from shelf_config import ShelfConfiguration


class FinalInventoryReconciler:
    """Reconciles inventory deltas with the immutable interaction evidence ledger."""

    def __init__(self, catalog: ProductCatalog, shelves: ShelfConfiguration, *, max_bundle_items: int = 4, min_vision_confidence: float = .75) -> None:
        self._catalog = catalog
        self._shelves = shelves
        self._max_bundle_items = max_bundle_items
        self._min_vision_confidence = min_vision_confidence

    def reconcile(
        self,
        *,
        session_id: str,
        baseline: dict[str, ShelfInventory],
        final: dict[str, ShelfInventory],
        ledger_results: list[FusionResult],
    ) -> list[FusionResult]:
        if not self._valid_snapshots(baseline, final):
            return [
                self._unresolved(
                    session_id=session_id,
                    shelf_id=None,
                    sku=None,
                    action=None,
                    reason="final_inventory_invalid",
                )
            ]

        confirmed: Counter[tuple[str, str]] = Counter()
        unresolved = []
        resolved_ids = {result.evidence.get("resolves_unresolved_event_id") for result in ledger_results if result.status == FusionStatus.CONFIRMED}
        confirmed_weights = {result.evidence.get("weight_event_id") for result in ledger_results if result.status == FusionStatus.CONFIRMED}
        for result in ledger_results:
            shelf_id = result.source_shelf or result.destination_shelf
            if result.status == FusionStatus.CONFIRMED and result.sku_id and result.action and shelf_id:
                confirmed[(shelf_id, result.sku_id)] += result.quantity * (1 if result.action == EventAction.PICKUP else -1)
            elif result.status == FusionStatus.UNRESOLVED and result.event_id not in resolved_ids:
                # Never reuse the full aggregate weight from a child whose
                # parent transition has already been confirmed.
                weight_id = result.evidence.get("weight_event_id")
                if weight_id and weight_id in confirmed_weights:
                    continue
                unresolved.append(result)

        results: list[FusionResult] = []
        for shelf_id, baseline_inventory in baseline.items():
            final_inventory = final[shelf_id]
            all_skus = set(baseline_inventory.counts) | set(final_inventory.counts)
            all_skus.update(sku for shelf, sku in confirmed if shelf == shelf_id)
            missing = {
                sku: baseline_inventory.counts.get(sku, 0) - final_inventory.counts.get(sku, 0) - confirmed[(shelf_id, sku)]
                for sku in all_skus
            }
            for source in unresolved:
                if (source.source_shelf or source.destination_shelf) != shelf_id or source.action is None:
                    continue
                # A single net weight cannot prove simultaneous opposing moves.
                if source.evidence.get("reason") == "mixed_direction_bundle" or (source.evidence.get("vision") or {}).get("opposite_count_changes"):
                    continue
                sign = 1 if source.action == EventAction.PICKUP else -1
                available = {sku: abs(value) for sku, value in missing.items() if value * sign > 0}
                available = {
                    sku: quantity for sku, quantity in available.items()
                    if math.isfinite(final_inventory.confidences.get(sku, baseline_inventory.confidences.get(sku, 0.0)))
                    and final_inventory.confidences.get(sku, baseline_inventory.confidences.get(sku, 0.0)) >= self._min_vision_confidence
                }
                solutions = self._matching_final_bundles(available, source)
                if len(solutions) != 1:
                    continue
                items, expected, tolerance = solutions[0]
                group = str(uuid5(NAMESPACE_URL, f"final-bundle|{session_id}|{source.event_id}"))
                confidence = min(
                    final_inventory.confidences.get(sku, baseline_inventory.confidences.get(sku, 0.0))
                    for sku in items
                )
                for sku, quantity in sorted(items.items()):
                    results.append(self._confirmed_correction(
                        session_id=session_id, shelf_id=shelf_id, sku=sku,
                        action=source.action, source=source,
                        baseline_count=baseline_inventory.counts.get(sku, 0),
                        final_count=final_inventory.counts.get(sku, 0),
                        confidence=confidence,
                        quantity=quantity, items=items, expected=expected, tolerance=tolerance, group=group,
                        previous_counts=baseline_inventory.counts, current_counts=final_inventory.counts,
                    ))
                    missing[sku] -= quantity * sign
            for sku, quantity in sorted(missing.items()):
                if quantity:
                    results.append(self._unresolved(
                        session_id=session_id, shelf_id=shelf_id, sku=sku,
                        action=EventAction.PICKUP if quantity > 0 else EventAction.RETURN,
                        reason="inventory_delta_missing_compatible_weight_evidence",
                    ))
        return results

    def _matching_final_bundles(self, available: dict[str, int], source: FusionResult) -> list[tuple[dict[str, int], float, float]]:
        """Final vision constrains the quantities; weight only disambiguates.

        Stop at two solutions: neither may be auto-selected when both fit.
        This solver is never used on the shopping fast path.
        """
        if source.weight_delta_g is None or not math.isfinite(source.weight_delta_g):
            return []
        sign = -1 if source.action == EventAction.PICKUP else 1
        if source.weight_delta_g * sign <= 0:
            return []
        skus = sorted(available)
        solutions = []
        def search(index, budget, items, expected, tolerance):
            if len(solutions) >= 2:
                return
            if index == len(skus):
                if items and abs(abs(source.weight_delta_g) - expected) <= tolerance:
                    solutions.append((dict(items), expected, tolerance))
                return
            sku = skus[index]
            product = self._catalog.get_by_sku(sku)
            if product is None or self._shelves.shelf_for_sku(sku) is None:
                search(index + 1, budget, items, expected, tolerance)
                return
            if source.action == EventAction.PICKUP and self._shelves.shelf_for_sku(sku) != source.source_shelf:
                search(index + 1, budget, items, expected, tolerance)
                return
            mean = product.calibration_mean_g or product.unit_weight_grams
            allowed = SensorFusionEngine._weight_tolerance(product)
            for quantity in range(min(available[sku], budget) + 1):
                if quantity:
                    items[sku] = quantity
                else:
                    items.pop(sku, None)
                search(index + 1, budget - quantity, items, expected + mean * quantity, tolerance + allowed * quantity)
            items.pop(sku, None)
        search(0, self._max_bundle_items, {}, 0.0, 0.0)
        return solutions

    def _confirmed_correction(
        self,
        *,
        session_id: str,
        shelf_id: str,
        sku: str,
        action: EventAction,
        source: FusionResult,
        baseline_count: int,
        final_count: int,
        confidence: float,
        quantity: int,
        items: dict[str, int],
        expected: float,
        tolerance: float,
        group: str,
        previous_counts: dict[str, int],
        current_counts: dict[str, int],
    ) -> FusionResult:
        product = self._catalog.get_by_sku(sku)
        assert product is not None
        expected_shelf = self._shelves.shelf_for_sku(sku)
        placement = (
            PlacementStatus.CORRECT
            if expected_shelf == shelf_id
            else PlacementStatus.WRONG_SHELF
        )
        event_id = str(
            uuid5(
                NAMESPACE_URL,
                f"final-reconcile|{session_id}|{source.event_id}|{sku}|{action.value}",
            )
        )
        expected_weight = (product.calibration_mean_g or product.unit_weight_grams) * quantity
        residual = abs(abs(source.weight_delta_g or 0.0) - expected)
        return FusionResult(
            event_id=event_id,
            action=action,
            status=FusionStatus.CONFIRMED,
            sku_id=sku,
            track_id=None,
            source_shelf=shelf_id if action == EventAction.PICKUP else None,
            destination_shelf=shelf_id if action == EventAction.RETURN else None,
            expected_shelf=expected_shelf,
            placement_status=placement,
            vision_confidence=confidence,
            weight_delta_g=source.weight_delta_g,
            expected_weight_g=expected_weight,
            weight_match_score=max(
                0.0, 1.0 - residual / max(tolerance, 1e-6)
            ),
            timestamp_monotonic=source.timestamp_monotonic,
            quantity=quantity,
            interaction_group_id=group,
            evidence={
                "reason": "final_inventory_reconciliation",
                "baseline_count": baseline_count,
                "final_count": final_count,
                "resolves_unresolved_event_id": source.event_id,
                "source_evidence": source.evidence,
                "weight_event_id": source.evidence.get("weight_event_id"),
                "interaction_group_id": group,
                "bundle_items": items,
                "actual_aggregate_delta_g": source.weight_delta_g,
                "expected_aggregate_weight_g": expected,
                "aggregate_tolerance_g": tolerance,
                "previous_counts": previous_counts,
                "current_counts": current_counts,
            },
        )

    def _unresolved(
        self,
        *,
        session_id: str,
        shelf_id: str | None,
        sku: str | None,
        action: EventAction | None,
        reason: str,
        ordinal: int = 0,
    ) -> FusionResult:
        event_id = str(
            uuid5(
                NAMESPACE_URL,
                f"final-unresolved|{session_id}|{shelf_id}|{sku}|{action}|{reason}|{ordinal}",
            )
        )
        return FusionResult(
            event_id=event_id,
            action=action,
            status=FusionStatus.UNRESOLVED,
            sku_id=sku,
            track_id=None,
            source_shelf=shelf_id if action == EventAction.PICKUP else None,
            destination_shelf=shelf_id if action == EventAction.RETURN else None,
            expected_shelf=self._shelves.shelf_for_sku(sku) if sku else None,
            placement_status=PlacementStatus.UNKNOWN,
            vision_confidence=None,
            weight_delta_g=None,
            expected_weight_g=None,
            weight_match_score=None,
            timestamp_monotonic=0.0,
            evidence={"reason": reason, "mode": "final_inventory_reconciliation"},
        )

    @staticmethod
    def _opposite(action: EventAction) -> EventAction:
        return EventAction.RETURN if action == EventAction.PICKUP else EventAction.PICKUP

    @staticmethod
    def _valid_snapshots(
        baseline: dict[str, ShelfInventory],
        final: dict[str, ShelfInventory],
    ) -> bool:
        return bool(baseline) and set(baseline) == set(final) and all(
            inventory.valid for inventory in (*baseline.values(), *final.values())
        )
