from __future__ import annotations

from collections import Counter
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

    def __init__(self, catalog: ProductCatalog, shelves: ShelfConfiguration) -> None:
        self._catalog = catalog
        self._shelves = shelves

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

        confirmed: Counter[tuple[str, str, EventAction]] = Counter()
        unresolved = []
        for result in ledger_results:
            shelf_id = result.source_shelf or result.destination_shelf
            if result.status == FusionStatus.CONFIRMED and result.sku_id and result.action and shelf_id:
                confirmed[(shelf_id, result.sku_id, result.action)] += 1
            elif result.status == FusionStatus.UNRESOLVED:
                unresolved.append(result)

        results: list[FusionResult] = []
        for shelf_id, baseline_inventory in baseline.items():
            final_inventory = final[shelf_id]
            all_skus = set(baseline_inventory.counts) | set(final_inventory.counts)
            for sku in sorted(all_skus):
                net_removed = baseline_inventory.counts.get(sku, 0) - final_inventory.counts.get(sku, 0)
                if net_removed == 0:
                    continue
                action = EventAction.PICKUP if net_removed > 0 else EventAction.RETURN
                required = abs(net_removed)
                already = confirmed[(shelf_id, sku, action)]
                opposite = confirmed[(shelf_id, sku, self._opposite(action))]
                missing = required - max(0, already - opposite)
                for ordinal in range(max(0, missing)):
                    evidence = self._matching_unresolved(
                        unresolved,
                        shelf_id=shelf_id,
                        sku=sku,
                        action=action,
                    )
                    if evidence is None:
                        results.append(
                            self._unresolved(
                                session_id=session_id,
                                shelf_id=shelf_id,
                                sku=sku,
                                action=action,
                                reason="inventory_delta_missing_compatible_weight_evidence",
                                ordinal=ordinal,
                            )
                        )
                        continue
                    unresolved.remove(evidence)
                    results.append(
                        self._confirmed_correction(
                            session_id=session_id,
                            shelf_id=shelf_id,
                            sku=sku,
                            action=action,
                            source=evidence,
                            baseline_count=baseline_inventory.counts.get(sku, 0),
                            final_count=final_inventory.counts.get(sku, 0),
                            confidence=final_inventory.confidences.get(
                                sku, baseline_inventory.confidences.get(sku, 0.0)
                            ),
                            ordinal=ordinal,
                        )
                    )
        return results

    def _matching_unresolved(
        self,
        candidates: list[FusionResult],
        *,
        shelf_id: str,
        sku: str,
        action: EventAction,
    ) -> FusionResult | None:
        product = self._catalog.get_by_sku(sku)
        if product is None:
            return None
        compatible = []
        for result in candidates:
            actual_shelf = result.source_shelf or result.destination_shelf
            if actual_shelf != shelf_id or result.action != action or result.weight_delta_g is None:
                continue
            if result.sku_id not in {None, sku}:
                continue
            expected_weight = product.calibration_mean_g or product.unit_weight_grams
            tolerance = SensorFusionEngine._weight_tolerance(product)
            residual = abs(abs(result.weight_delta_g) - expected_weight)
            if residual <= tolerance:
                compatible.append((residual, result))
        return min(compatible, key=lambda item: item[0], default=(None, None))[1]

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
        ordinal: int,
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
                f"final-reconcile|{session_id}|{shelf_id}|{sku}|{action.value}|{ordinal}",
            )
        )
        expected_weight = product.calibration_mean_g or product.unit_weight_grams
        tolerance = SensorFusionEngine._weight_tolerance(product)
        residual = abs(abs(source.weight_delta_g or 0.0) - expected_weight)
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
            evidence={
                "reason": "final_inventory_reconciliation",
                "baseline_count": baseline_count,
                "final_count": final_count,
                "resolves_unresolved_event_id": source.event_id,
                "source_evidence": source.evidence,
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
