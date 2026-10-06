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

    def __init__(self, catalog: ProductCatalog, shelves: ShelfConfiguration, *, max_bundle_items: int = 4, min_vision_confidence: float = .75,
                 fusion_time_window_ms: int = 2500, weight_noise_tolerance_g: float = 0.0) -> None:
        self._catalog = catalog
        self._shelves = shelves
        self._max_bundle_items = max_bundle_items
        self._min_vision_confidence = min_vision_confidence
        self._no_net_window_seconds = fusion_time_window_ms / 1000
        if not math.isfinite(weight_noise_tolerance_g) or weight_noise_tolerance_g < 0:
            raise ValueError("Invalid no-net weight noise tolerance")
        self._weight_noise_tolerance_g = weight_noise_tolerance_g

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
        for result in ledger_results:
            if result.status == FusionStatus.NO_CHANGE:
                resolved_ids.update(result.evidence.get("resolves_unresolved_event_ids", []))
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

        results: list[FusionResult] = self._resolve_no_net_pairs(session_id, baseline, final, ledger_results, confirmed, resolved_ids)
        newly_resolved = {event_id for result in results for event_id in result.evidence["resolves_unresolved_event_ids"]}
        unresolved = [result for result in unresolved if result.event_id not in newly_resolved]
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
                # A shopping event isolated an unchanged older discrepancy.
                # Its weight cannot later be reassigned to that historical SKU.
                historical = (source.evidence.get("vision") or {}).get("historical_count_changes") or {}
                available = {sku: quantity for sku, quantity in available.items() if sku not in historical}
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

    def _resolve_no_net_pairs(self, session_id, baseline, final, ledger_results, confirmed, resolved_ids):
        """Audit a rapid pickup/put-back without inventing product identity.

        Both independent weights and a fresh, high-confidence inventory must
        return to the accounted reference. Never cancel just by summing weights.
        """
        results = []
        eligible_reasons = {"no_usable_count_changes", "aggregate_weight_mismatch", "mixed_direction_bundle"}
        for shelf, original in baseline.items():
            inventory = final[shelf]
            if any(type(quantity) is not int or quantity < 0 for snapshot in (original, inventory)
                   for quantity in snapshot.counts.values()):
                continue
            expected = {sku: original.counts.get(sku, 0) - confirmed[(shelf, sku)]
                        for sku in set(original.counts) | set(inventory.counts)}
            if inventory.counts != expected or any(quantity < 0 for quantity in expected.values()):
                continue
            if any(type(inventory.confidences.get(sku, 0)) not in {int, float}
                   or not math.isfinite(inventory.confidences.get(sku, 0))
                   or inventory.confidences.get(sku, 0) < self._min_vision_confidence
                   for sku, quantity in expected.items() if quantity):
                continue
            raw = []
            seen = set()
            for result in ledger_results:
                weight_id = result.evidence.get("weight_event_id")
                if ((result.source_shelf or result.destination_shelf) == shelf and weight_id
                        and result.evidence.get("weight") and weight_id not in seen):
                    seen.add(weight_id)
                    raw.append(result)
            # Non-overlapping, consecutive pairs. Other shelf events cannot
            # block this shelf, but intervening moves on this shelf do.
            index = 0
            while index + 1 < len(raw):
                pickup, returned = raw[index:index + 2]
                index += 1
                if (pickup.status != FusionStatus.UNRESOLVED or returned.status != FusionStatus.UNRESOLVED
                        or pickup.event_id in resolved_ids or returned.event_id in resolved_ids
                        or pickup.action != EventAction.PICKUP or returned.action != EventAction.RETURN
                        or any(result.evidence.get("reason") not in eligible_reasons for result in (pickup, returned))
                        or not 0 <= returned.timestamp_monotonic - pickup.timestamp_monotonic <= self._no_net_window_seconds):
                    continue
                first, last = pickup.evidence["weight"], returned.evidence["weight"]
                if any(type(weight.get("sample_count")) is not int or weight["sample_count"] < 2 for weight in (first, last)):
                    continue
                values = [first.get("before_weight_g"), first.get("after_weight_g"),
                          last.get("before_weight_g"), last.get("after_weight_g"),
                          pickup.weight_delta_g, returned.weight_delta_g]
                if any(type(value) not in {int, float} or not math.isfinite(value) for value in values):
                    continue
                before, low, low_again, after, removed, added = values
                if (removed >= 0 or added <= 0 or first.get("shelf_id") != shelf or last.get("shelf_id") != shelf
                        or abs(low - low_again) > self._weight_noise_tolerance_g
                        or abs(before - after) > self._weight_noise_tolerance_g
                        or abs(removed + added) > self._weight_noise_tolerance_g
                        or abs((low - before) - removed) > .01 or abs((after - low_again) - added) > .01):
                    continue
                captured = inventory.captured_at_monotonic if inventory.frame_captured_at_monotonic is None else inventory.frame_captured_at_monotonic
                if type(captured) not in {int, float} or not math.isfinite(captured) or captured < returned.timestamp_monotonic:
                    continue
                sources = [pickup.event_id, returned.event_id]
                results.append(FusionResult(
                    event_id=str(uuid5(NAMESPACE_URL, f"no-net|{session_id}|{shelf}|{sources}")),
                    action=None, status=FusionStatus.NO_CHANGE, sku_id=None, track_id=None,
                    source_shelf=shelf, destination_shelf=None, expected_shelf=None,
                    placement_status=PlacementStatus.UNKNOWN, vision_confidence=None,
                    weight_delta_g=removed + added, expected_weight_g=None, weight_match_score=None,
                    timestamp_monotonic=returned.timestamp_monotonic, quantity=0,
                    evidence={"reason": "no_net_inventory_reconciliation", "resolution_mode": "no_net_change",
                        "resolves_unresolved_event_ids": sources, "inventory_counts": inventory.counts,
                        "weight_before_g": before, "weight_after_g": after,
                        "weight_noise_tolerance_g": self._weight_noise_tolerance_g,
                        "neutralized_evidence": [pickup.evidence, returned.evidence]},
                ))
                index += 1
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
            onset_id=source.onset_id,
            evidence={
                "reason": "final_inventory_reconciliation",
                "baseline_count": baseline_count,
                "final_count": final_count,
                "resolves_unresolved_event_id": source.event_id,
                "source_evidence": source.evidence,
                "onset_id": source.onset_id,
                "latency_trace": source.evidence.get("latency_trace", {}),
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
