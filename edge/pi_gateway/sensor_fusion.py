from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import NAMESPACE_URL, uuid5

from models import (
    EventAction,
    FusionResult,
    FusionStatus,
    PlacementStatus,
    VisionCandidate,
    WeightEvent,
)
from product_catalog import ProductCatalog
from shelf_config import ShelfConfiguration


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SensorFusionConfig:
    fusion_time_window_ms: int = 2500
    min_vision_confidence: float = 0.75
    max_pending_evidence: int = 128
    max_interaction_bundle_items: int = 4


@dataclass(frozen=True)
class BundleAssessment:
    items: dict[str, int]
    expected_weight_g: float = 0.0
    tolerance_g: float = 0.0
    confidence: float = 0.0
    reason: str | None = None


class SensorFusionEngine:
    """Correlates independent vision and weight evidence; neither mutates cart."""

    def __init__(
        self,
        *,
        catalog: ProductCatalog,
        shelves: ShelfConfiguration,
        config: SensorFusionConfig,
    ) -> None:
        self.catalog = catalog
        self.shelves = shelves
        self.config = config
        self._vision: list[VisionCandidate] = []
        self._weights: list[WeightEvent] = []
        self._seen_vision_ids: set[str] = set()
        self._seen_weight_ids: set[str] = set()

    def reset_pending(self, *, processed_results: list[FusionResult] | None = None) -> None:
        self._vision.clear()
        self._weights.clear()
        self._seen_vision_ids.clear()
        self._seen_weight_ids.clear()
        for result in processed_results or []:
            if result.evidence.get("vision_candidate_id"):
                self._seen_vision_ids.add(str(result.evidence["vision_candidate_id"]))
            if result.evidence.get("weight_event_id"):
                self._seen_weight_ids.add(str(result.evidence["weight_event_id"]))

    @property
    def has_pending_evidence(self) -> bool:
        return bool(self._weights or self._vision)

    def ingest_vision(self, candidate: VisionCandidate) -> list[FusionResult]:
        if candidate.candidate_id in self._seen_vision_ids:
            return []
        self._seen_vision_ids.add(candidate.candidate_id)
        match = self._closest_weight(candidate)
        if match is None:
            overflow: list[FusionResult] = []
            if len(self._vision) >= self.config.max_pending_evidence:
                overflow.append(
                    self._unresolved(
                        self._vision.pop(0), None, "vision_evidence_buffer_overflow"
                    )
                )
            self._vision.append(candidate)
            return overflow
        self._weights.remove(match)
        return self._fuse_results(candidate, match)

    def ingest_weight(self, event: WeightEvent) -> list[FusionResult]:
        if event.event_id in self._seen_weight_ids:
            return []
        self._seen_weight_ids.add(event.event_id)
        match = self._closest_vision(event)
        if match is None:
            overflow: list[FusionResult] = []
            if len(self._weights) >= self.config.max_pending_evidence:
                overflow.append(
                    self._unresolved(
                        None, self._weights.pop(0), "weight_evidence_buffer_overflow"
                    )
                )
            self._weights.append(event)
            return overflow
        self._vision.remove(match)
        return self._fuse_results(match, event)

    def _fuse_results(self, vision: VisionCandidate, weight: WeightEvent) -> list[FusionResult]:
        # Keep the legacy motion-tracking single-event API and IDs intact.
        if "count_changes" not in vision.evidence:
            return [self.fuse(vision, weight)]
        return self.fuse_bundle(vision, weight)

    def assess_bundle(self, vision: VisionCandidate, weight: WeightEvent) -> BundleAssessment:
        """Pure validation shared by adaptive retry and final bundle fusion."""
        raw = vision.evidence.get("count_changes", {})
        items: dict[str, int] = {}
        def rejected(reason: str) -> BundleAssessment:
            return BundleAssessment(items, reason=reason)
        if not self._same_onset(vision, weight):
            return rejected("onset_identity_conflict")
        if not self._capture_time_compatible(vision, weight):
            return rejected("outside_fusion_time_window")
        if vision.evidence.get("opposite_count_changes"):
            return rejected("mixed_direction_bundle")
        if vision.evidence.get("valid") is False:
            return rejected(vision.evidence.get("invalid_reason") or "invalid_vision_inventory")
        if not isinstance(raw, dict) or not raw:
            return rejected("no_usable_count_changes")
        for identifier, quantity in raw.items():
            if not isinstance(identifier, str) or type(quantity) is not int or quantity < 1:
                return rejected("invalid_bundle_quantity")
            product = self.catalog.resolve_product(identifier)
            if product is None:
                return rejected("vision_label_not_in_catalog")
            items[product.sku] = items.get(product.sku, 0) + quantity
        if sum(items.values()) > self.config.max_interaction_bundle_items:
            return rejected("interaction_bundle_limit_exceeded")
        actual_shelf = vision.source_shelf if vision.action == EventAction.PICKUP else vision.destination_shelf
        if not self._within_window(vision.timestamp_monotonic, weight.timestamp_monotonic):
            return rejected("outside_fusion_time_window")
        if actual_shelf is None or actual_shelf != weight.shelf_id:
            return rejected("shelf_evidence_conflict")
        if vision.evidence.get("weight_event_id", weight.event_id) != weight.event_id:
            return rejected("weight_event_identity_conflict")
        sign = -1 if vision.action == EventAction.PICKUP else 1
        if not math.isfinite(weight.delta_weight_g) or weight.delta_weight_g * sign <= 0:
            return rejected("weight_direction_conflict")
        confidences = vision.evidence.get("bundle_confidences", vision.label_scores)
        confidence_values = [vision.stable_label_confidence] + [float(confidences.get(sku, vision.stable_label_confidence)) for sku in items]
        if not all(math.isfinite(value) for value in confidence_values):
            return rejected("vision_confidence_below_threshold")
        confidence = min(confidence_values)
        expected, tolerance = 0.0, 0.0
        for sku, quantity in items.items():
            product = self.catalog.get_by_sku(sku)
            expected_shelf = self.shelves.shelf_for_sku(sku)
            if expected_shelf is None:
                return rejected("sku_shelf_mapping_missing_or_ambiguous")
            if vision.action == EventAction.PICKUP and expected_shelf != actual_shelf:
                return rejected("pickup_source_conflicts_catalog")
            expected += (product.calibration_mean_g or product.unit_weight_grams) * quantity
            tolerance += self._weight_tolerance(product) * quantity
        matched = abs(abs(weight.delta_weight_g) - expected) <= tolerance
        if confidence < self.config.min_vision_confidence:
            return BundleAssessment(items, expected, tolerance, confidence, "vision_confidence_below_threshold")
        logger.info(
            "BUNDLE_WEIGHT_CHECK event=%s shelf=%s action=%s items=%s actual_g=%.2f expected_g=%.2f tolerance_g=%.2f matched=%s",
            weight.event_id, weight.shelf_id, vision.action.value, items,
            abs(weight.delta_weight_g), expected, tolerance, str(matched).lower(),
        )
        return BundleAssessment(items, expected, tolerance, confidence, None if matched else "aggregate_weight_mismatch")

    def recover_bundle_quantity(
        self, vision: VisionCandidate, weight: WeightEvent,
        *, cart_quantity: Callable[[str], int] | None = None,
        allow_before_retry: bool = False,
    ) -> VisionCandidate:
        """Recover uniquely supported quantities, never select a nearest mass.

        The same-SKU search runs first, but a solution is not accepted until
        competing shelf bundles have also been ruled out. No camera/model work
        or cart mutation happens here. A missing return-cart provider fails shut.
        Shopping orchestration can explicitly try this before visual retry.
        """
        assessment = self.assess_bundle(vision, weight)
        if (not allow_before_retry and not vision.evidence.get("retried")) or assessment.reason != "aggregate_weight_mismatch":
            return vision
        observed = assessment.items
        allowed = set(self.shelves.expected_skus(weight.shelf_id))
        if not observed or not set(observed).issubset(allowed):
            return vision
        previous = vision.evidence.get("previous_counts") or {}
        correct_overcount = self._can_correct_visual_overcount(vision, weight, assessment)
        lower_bounds = {sku: 1 if correct_overcount else quantity for sku, quantity in observed.items()}
        limits: dict[str, int] = {}
        weights: dict[str, tuple[float, float]] = {}
        maximum = self.config.max_interaction_bundle_items
        for sku in sorted(allowed):
            available = previous.get(sku, 0) if vision.action == EventAction.PICKUP else (
                cart_quantity(sku) if cart_quantity is not None else 0
            )
            if type(available) is not int or available < 0:
                return vision
            product = self.catalog.get_by_sku(sku)
            if product is None or self.shelves.shelf_for_sku(sku) != weight.shelf_id:
                # Unknown available stock could be a competing completion;
                # uniqueness cannot be established by silently excluding it.
                if available or sku in observed:
                    return vision
                continue
            expected = product.calibration_mean_g or product.unit_weight_grams
            tolerance = self._weight_tolerance(product)
            if not math.isfinite(expected) or expected <= 0 or not math.isfinite(tolerance) or tolerance < 0:
                return vision
            limits[sku] = min(available, maximum)
            if correct_overcount and sku in observed:
                limits[sku] = min(limits[sku], observed[sku])
            weights[sku] = (expected, tolerance)

        solutions: list[tuple[dict[str, int], float, float]] = []

        def consider(items: dict[str, int], expected: float, tolerance: float) -> None:
            if abs(abs(weight.delta_weight_g) - expected) <= tolerance and not any(
                existing == items for existing, _, _ in solutions
            ):
                solutions.append((dict(items), expected, tolerance))

        feasible = all(limits.get(sku, 0) >= qty for sku, qty in lower_bounds.items())
        if feasible and len(observed) == 1:
            sku, lower = next(iter(observed.items()))
            expected, tolerance = weights[sku]
            for quantity in range(lower, limits[sku] + 1):
                consider({sku: quantity}, expected * quantity, tolerance * quantity)
                if len(solutions) >= 2:
                    break

        # Bound CPU work as well as physical units for unusually large catalogs
        # or limits. An exhausted search cannot establish uniqueness.
        nodes = 0
        exhausted = False
        skus = sorted(limits, key=lambda sku: (sku not in observed, sku))
        lower_remaining = [sum(lower_bounds.get(sku, 0) for sku in skus[index:]) for index in range(len(skus) + 1)]

        def search(index: int, remaining: int, items: dict[str, int], expected: float, tolerance: float) -> None:
            nonlocal nodes, exhausted
            if len(solutions) >= 2 or exhausted or remaining < lower_remaining[index]:
                return
            nodes += 1
            if nodes > 10_000:
                exhausted = True
                return
            if index == len(skus):
                consider(items, expected, tolerance)
                return
            sku = skus[index]
            unit_weight, unit_tolerance = weights[sku]
            for quantity in range(lower_bounds.get(sku, 0), min(limits[sku], remaining) + 1):
                if quantity:
                    items[sku] = quantity
                else:
                    items.pop(sku, None)
                search(index + 1, remaining - quantity, items,
                       expected + unit_weight * quantity, tolerance + unit_tolerance * quantity)
                if len(solutions) >= 2 or exhausted:
                    break
            items.pop(sku, None)

        if feasible and len(solutions) < 2:
            search(0, maximum, {}, 0.0, 0.0)
        recovered, expected, tolerance = solutions[0] if len(solutions) == 1 and not exhausted else ({}, 0.0, 0.0)
        if set(recovered).intersection(vision.evidence.get("historical_count_changes") or {}):
            # A previously isolated discrepancy is not a new visual lower
            # bound. Do not borrow its cart quantity to explain this weight.
            logger.warning("WEIGHT_GUIDED_BUNDLE_RECOVERY_BLOCKED event=%s reason=historical_unresolved_sku", weight.event_id)
            recovered, expected, tolerance = {}, 0.0, 0.0
        evidence = {
            **vision.evidence,
            "recovery_mode": "weight_guided_visual_overcount_correction" if correct_overcount else "weight_guided_quantity_completion",
            "recovery_quantity_lower_bounds": lower_bounds,
            "recovery_quantity_upper_bounds": limits,
            "observed_bundle_items": dict(observed),
            "recovered_bundle_items": recovered,
            "actual_aggregate_delta_g": weight.delta_weight_g,
            "expected_aggregate_weight_g": expected,
            "aggregate_tolerance_g": tolerance,
            # Two means at least two; searching further cannot permit recovery.
            "candidate_solution_count": len(solutions),
            "candidate_solution_count_capped": len(solutions) >= 2,
            "recovery_search_exhausted": exhausted,
        }
        logger.info(
            "WEIGHT_GUIDED_BUNDLE_RECOVERY event=%s shelf=%s action=%s observed=%s recovered=%s "
            "actual_g=%.2f expected_g=%.2f tolerance_g=%.2f solutions=%d search_exhausted=%s",
            weight.event_id, weight.shelf_id, vision.action.value, observed, recovered,
            weight.delta_weight_g, expected, tolerance, len(solutions), exhausted,
        )
        if recovered:
            if correct_overcount:
                logger.info("VISION_QUANTITY_CORRECTED event=%s shelf=%s observed=%s recovered=%s "
                            "actual_g=%.2f expected_g=%.2f tolerance_g=%.2f solutions=1",
                            weight.event_id, weight.shelf_id, observed, recovered,
                            weight.delta_weight_g, expected, tolerance)
            evidence["count_changes"] = recovered
            return replace(vision, evidence=evidence,
                           sku_id=next(iter(recovered)) if len(recovered) == 1 else None)
        return replace(vision, evidence=evidence)

    def _can_correct_visual_overcount(
        self, vision: VisionCandidate, weight: WeightEvent, assessment: BundleAssessment,
    ) -> bool:
        """Permit quantity uncertainty, NEVER discard a visual SKU identity.

        A partially visible, valid frame may hide a second unit. Every observed
        SKU still has a mandatory >=1 movement; all competing shelf quantities
        are searched using unchanged calibration/stock/cart limits. All-zero
        frames, single-SKU guesses and historical unresolved SKUs are excluded.
        """
        observed = assessment.items
        if (len(observed) < 2 or not any(quantity > 1 for quantity in observed.values())
                or vision.evidence.get("valid") is not True
                or vision.evidence.get("historical_count_changes")
                or assessment.expected_weight_g - assessment.tolerance_g <= abs(weight.delta_weight_g)):
            return False
        previous = vision.evidence.get("previous_counts")
        current = vision.evidence.get("current_counts")
        previous_confidences = vision.evidence.get("previous_confidences")
        if not all(isinstance(value, dict) for value in (previous, current, previous_confidences)):
            return False
        visible = False
        for sku, quantity in observed.items():
            before, after = previous.get(sku), current.get(sku, 0)
            if type(before) is not int or type(after) is not int or min(before, after) < 0:
                return False
            change = before - after if vision.action == EventAction.PICKUP else after - before
            confidence = previous_confidences.get(sku)
            if (change != quantity or type(confidence) not in {int, float}
                    or not math.isfinite(confidence) or confidence < self.config.min_vision_confidence):
                return False
            if after > 0:
                confidence = vision.label_scores.get(sku)
                if (type(confidence) not in {int, float} or not math.isfinite(confidence)
                        or confidence < self.config.min_vision_confidence):
                    return False
                visible = True
        return visible

    def fuse_bundle(self, vision: VisionCandidate, weight: WeightEvent) -> list[FusionResult]:
        assessment = self.assess_bundle(vision, weight)
        group = self._event_id(vision, weight)
        evidence = {
            **self._evidence(vision, weight, reason=assessment.reason or "confirmed"),
            "interaction_group_id": group,
            "bundle_items": assessment.items or vision.evidence.get("count_changes", {}),
            "actual_aggregate_delta_g": weight.delta_weight_g,
            "expected_aggregate_weight_g": assessment.expected_weight_g,
            "aggregate_tolerance_g": assessment.tolerance_g,
            "previous_counts": vision.evidence.get("previous_counts"),
            "current_counts": vision.evidence.get("current_counts"),
            "latency_trace": vision.evidence.get("latency_trace", {}),
        }
        for key in ("recovery_mode", "observed_bundle_items", "recovered_bundle_items",
                    "candidate_solution_count", "candidate_solution_count_capped", "recovery_search_exhausted"):
            if key in vision.evidence:
                evidence[key] = vision.evidence[key]
        if assessment.reason:
            result = self._unresolved(vision, weight, assessment.reason)
            return [replace(result, evidence=evidence, interaction_group_id=group)]
        score = max(0.0, 1.0 - abs(abs(weight.delta_weight_g) - assessment.expected_weight_g) / max(assessment.tolerance_g, 1e-6))
        results = []
        for sku, quantity in sorted(assessment.items.items()):
            expected_shelf = self.shelves.shelf_for_sku(sku)
            product = self.catalog.get_by_sku(sku)
            actual_shelf = vision.source_shelf or vision.destination_shelf
            results.append(FusionResult(
                event_id=str(uuid5(NAMESPACE_URL, f"bundle-child|{weight.event_id}|{vision.candidate_id}|{sku}")),
                action=vision.action, status=FusionStatus.CONFIRMED, sku_id=sku,
                track_id=vision.track_id, source_shelf=vision.source_shelf,
                destination_shelf=vision.destination_shelf, expected_shelf=expected_shelf,
                placement_status=PlacementStatus.CORRECT if expected_shelf == actual_shelf else PlacementStatus.WRONG_SHELF,
                vision_confidence=assessment.confidence, weight_delta_g=weight.delta_weight_g,
                expected_weight_g=(product.calibration_mean_g or product.unit_weight_grams) * quantity,
                weight_match_score=round(score, 4),
                timestamp_monotonic=max(vision.timestamp_monotonic, weight.timestamp_monotonic),
                onset_id=weight.onset_id,
                evidence=evidence, quantity=quantity, interaction_group_id=group,
            ))
        logger.info("FUSION_BUNDLE_CONFIRMED group=%s items=%s", group, assessment.items)
        logger.info("FUSION status=CONFIRMED group=%s items=%s", group, assessment.items)
        return results

    def expire(self, now_monotonic: float) -> list[FusionResult]:
        cutoff_seconds = self.config.fusion_time_window_ms / 1000.0
        results: list[FusionResult] = []
        expired_vision = [
            candidate
            for candidate in self._vision
            if now_monotonic - candidate.timestamp_monotonic > cutoff_seconds
        ]
        for candidate in expired_vision:
            self._vision.remove(candidate)
            results.append(self._unresolved(candidate, None, "weight_evidence_missing"))
        expired_weights = [
            event
            for event in self._weights
            if now_monotonic - event.timestamp_monotonic > cutoff_seconds
        ]
        for event in expired_weights:
            self._weights.remove(event)
            results.append(self._unresolved(None, event, "vision_evidence_missing"))
        return results

    def fuse(self, vision: VisionCandidate, weight: WeightEvent) -> FusionResult:
        if not self._same_onset(vision, weight):
            return self._unresolved(vision, weight, "onset_identity_conflict")
        if not self._capture_time_compatible(vision, weight):
            return self._unresolved(vision, weight, "outside_fusion_time_window")
        expected_sign = -1 if vision.action == EventAction.PICKUP else 1
        actual_shelf = (
            vision.source_shelf
            if vision.action == EventAction.PICKUP
            else vision.destination_shelf
        )
        time_delta_ms = abs(
            vision.timestamp_monotonic - weight.timestamp_monotonic
        ) * 1000.0

        if time_delta_ms > self.config.fusion_time_window_ms:
            return self._unresolved(vision, weight, "outside_fusion_time_window")
        if actual_shelf is None or actual_shelf != weight.shelf_id:
            return self._unresolved(vision, weight, "shelf_evidence_conflict")
        if not math.isfinite(weight.delta_weight_g) or weight.delta_weight_g * expected_sign <= 0:
            return self._unresolved(vision, weight, "weight_direction_conflict")
        if vision.sku_id is None:
            return self._unresolved(vision, weight, "ambiguous_or_missing_vision_identity")
        if not math.isfinite(vision.stable_label_confidence) or vision.stable_label_confidence < self.config.min_vision_confidence:
            return self._unresolved(vision, weight, "vision_confidence_below_threshold")

        product = self.catalog.resolve_product(vision.sku_id)
        if product is None:
            return self._unresolved(vision, weight, "vision_label_not_in_catalog")
        expected_shelf = self.shelves.shelf_for_sku(product.sku)
        if expected_shelf is None:
            return self._unresolved(vision, weight, "sku_shelf_mapping_missing_or_ambiguous")
        expected_weight = product.calibration_mean_g or product.unit_weight_grams
        tolerance = self._weight_tolerance(product)
        residual = abs(abs(weight.delta_weight_g) - expected_weight)
        if residual > tolerance:
            return self._unresolved(vision, weight, "weight_not_compatible_with_vision_sku")

        if vision.action == EventAction.PICKUP and expected_shelf != actual_shelf:
            return self._unresolved(vision, weight, "pickup_source_conflicts_catalog")

        placement = PlacementStatus.CORRECT
        if vision.action == EventAction.RETURN and expected_shelf != actual_shelf:
            placement = PlacementStatus.WRONG_SHELF

        score = max(0.0, 1.0 - residual / max(tolerance, 1e-6))
        result = FusionResult(
            event_id=self._event_id(vision, weight),
            action=vision.action,
            status=FusionStatus.CONFIRMED,
            sku_id=product.sku,
            track_id=vision.track_id,
            source_shelf=vision.source_shelf,
            destination_shelf=vision.destination_shelf,
            expected_shelf=expected_shelf,
            placement_status=placement,
            vision_confidence=vision.stable_label_confidence,
            weight_delta_g=weight.delta_weight_g,
            expected_weight_g=expected_weight,
            weight_match_score=round(score, 4),
            timestamp_monotonic=max(
                vision.timestamp_monotonic, weight.timestamp_monotonic
            ),
            evidence=self._evidence(vision, weight, reason="confirmed"),
            onset_id=weight.onset_id,
        )
        logger.info(
            "FUSION status=CONFIRMED event_id=%s action=%s sku=%s shelf=%s "
            "placement=%s vision_confidence=%.3f delta_g=%.2f weight_score=%.3f",
            result.event_id,
            result.action.value,
            result.sku_id,
            actual_shelf,
            result.placement_status.value,
            result.vision_confidence,
            result.weight_delta_g,
            result.weight_match_score,
        )
        return result

    def _closest_weight(self, vision: VisionCandidate) -> WeightEvent | None:
        expected_shelf = (
            vision.source_shelf
            if vision.action == EventAction.PICKUP
            else vision.destination_shelf
        )
        expected_sign = -1 if vision.action == EventAction.PICKUP else 1
        compatible = [
            event
            for event in self._weights
            if event.shelf_id == expected_shelf
            and self._same_onset(vision, event)
            and vision.evidence.get("weight_event_id", event.event_id) == event.event_id
            and event.delta_weight_g * expected_sign > 0
            and self._within_window(vision.timestamp_monotonic, event.timestamp_monotonic)
        ]
        return min(
            compatible,
            key=lambda event: abs(event.timestamp_monotonic - vision.timestamp_monotonic),
            default=None,
        )

    def _closest_vision(self, event: WeightEvent) -> VisionCandidate | None:
        compatible = []
        for vision in self._vision:
            shelf_id = (
                vision.source_shelf
                if vision.action == EventAction.PICKUP
                else vision.destination_shelf
            )
            expected_sign = -1 if vision.action == EventAction.PICKUP else 1
            if (
                shelf_id == event.shelf_id
                and self._same_onset(vision, event)
                and vision.evidence.get("weight_event_id", event.event_id) == event.event_id
                and event.delta_weight_g * expected_sign > 0
                and self._within_window(vision.timestamp_monotonic, event.timestamp_monotonic)
            ):
                compatible.append(vision)
        return min(
            compatible,
            key=lambda vision: abs(event.timestamp_monotonic - vision.timestamp_monotonic),
            default=None,
        )

    def _within_window(self, left: float, right: float) -> bool:
        return abs(left - right) * 1000.0 <= self.config.fusion_time_window_ms

    @staticmethod
    def _same_onset(vision: VisionCandidate, weight: WeightEvent) -> bool:
        # Legacy motion evidence has neither ID. Once either source carries
        # one, both must match; timing/shelf/weight checks still apply.
        return vision.onset_id == weight.onset_id

    def _capture_time_compatible(self, vision: VisionCandidate, weight: WeightEvent) -> bool:
        # Onset frames carry Unix capture time in addition to local monotonic
        # time. Fresh recapture after a reboot cannot masquerade as a frame
        # contemporaneous with old settled evidence. Reconciliation remains
        # the separate, durable path for older physical interactions.
        captured = vision.evidence.get("vision_captured_at_unix_ms")
        if weight.onset_id is None or captured is None:
            return True  # Legacy tracker evidence has its existing time checks.
        return (type(captured) in {int, float} and math.isfinite(captured)
                and abs(captured - weight.created_at_unix_ms) <= self.config.fusion_time_window_ms
                and (weight.onset_created_at_unix_ms is None or captured >= weight.onset_created_at_unix_ms))

    def weight_timeout(self, onset) -> FusionResult:
        return FusionResult(
            event_id=str(uuid5(NAMESPACE_URL, f"weight-timeout|{onset.onset_id}")),
            onset_id=onset.onset_id, action=onset.direction, status=FusionStatus.UNRESOLVED,
            sku_id=None, track_id=None,
            source_shelf=onset.shelf_id if onset.direction == EventAction.PICKUP else None,
            destination_shelf=onset.shelf_id if onset.direction == EventAction.RETURN else None,
            expected_shelf=None, placement_status=PlacementStatus.UNKNOWN,
            vision_confidence=None, weight_delta_g=None, expected_weight_g=None, weight_match_score=None,
            timestamp_monotonic=time.monotonic(),
            evidence={"reason": "WEIGHT_TIMEOUT", "onset_id": onset.onset_id,
                      "observed_delta_g": onset.observed_delta_g,
                      "latency_trace": {"weight_onset_at_unix_ms": onset.created_at_unix_ms}},
        )

    @staticmethod
    def _weight_tolerance(product) -> float:
        tolerance = product.tolerance_grams
        if product.calibration_std_dev_g is not None:
            tolerance = max(tolerance, product.calibration_std_dev_g * 3.0)
        mean = product.calibration_mean_g or product.unit_weight_grams
        if product.calibration_min_g is not None:
            tolerance = max(tolerance, abs(mean - product.calibration_min_g))
        if product.calibration_max_g is not None:
            tolerance = max(tolerance, abs(product.calibration_max_g - mean))
        return tolerance

    def _unresolved(
        self,
        vision: VisionCandidate | None,
        weight: WeightEvent | None,
        reason: str,
    ) -> FusionResult:
        event_id = (
            self._event_id(vision, weight)
            if vision is not None and weight is not None
            else str(uuid5(NAMESPACE_URL, f"unresolved|{vision.candidate_id if vision else ''}|{weight.event_id if weight else ''}|{reason}"))
        )
        action = vision.action if vision else (
            EventAction.PICKUP
            if weight and weight.delta_weight_g < 0
            else EventAction.RETURN if weight else None
        )
        product = (
            self.catalog.resolve_product(vision.sku_id)
            if vision and vision.sku_id
            else None
        )
        expected_shelf = self.shelves.shelf_for_sku(product.sku) if product else None
        result = FusionResult(
            event_id=event_id,
            action=action,
            status=FusionStatus.UNRESOLVED,
            sku_id=product.sku if product else vision.sku_id if vision else None,
            track_id=vision.track_id if vision else None,
            source_shelf=vision.source_shelf if vision else (weight.shelf_id if weight and action == EventAction.PICKUP else None),
            destination_shelf=vision.destination_shelf if vision else (weight.shelf_id if weight and action == EventAction.RETURN else None),
            expected_shelf=expected_shelf,
            placement_status=PlacementStatus.UNKNOWN,
            vision_confidence=vision.stable_label_confidence if vision else None,
            weight_delta_g=weight.delta_weight_g if weight else None,
            expected_weight_g=(product.calibration_mean_g or product.unit_weight_grams) if product else None,
            weight_match_score=None,
            timestamp_monotonic=max(
                vision.timestamp_monotonic if vision else 0.0,
                weight.timestamp_monotonic if weight else 0.0,
            ),
            evidence=self._evidence(vision, weight, reason=reason),
            onset_id=weight.onset_id if weight else vision.onset_id if vision else None,
        )
        logger.warning(
            "FUSION status=UNRESOLVED event_id=%s reason=%s track=%s shelf=%s delta_g=%s",
            result.event_id,
            reason,
            result.track_id,
            result.source_shelf or result.destination_shelf,
            result.weight_delta_g,
        )
        return result

    @staticmethod
    def _event_id(vision: VisionCandidate, weight: WeightEvent) -> str:
        return str(uuid5(NAMESPACE_URL, f"{vision.candidate_id}|{weight.event_id}"))

    @staticmethod
    def _evidence(
        vision: VisionCandidate | None,
        weight: WeightEvent | None,
        *,
        reason: str,
    ) -> dict:
        return {
            "reason": reason,
            "unresolved_reason": {
                "vision_evidence_missing": "AI_TIMEOUT", "weight_evidence_missing": "WEIGHT_TIMEOUT",
                "aggregate_weight_mismatch": "VISION_WEIGHT_MISMATCH",
                "weight_not_compatible_with_vision_sku": "VISION_WEIGHT_MISMATCH",
                "vision_confidence_below_threshold": "LOW_CONFIDENCE",
                "ambiguous_quantity": "AMBIGUOUS_QUANTITY",
                "invalid_vision_inventory": "VISION_INVALID",
                "no_usable_count_changes": "VISION_INVALID",
                "ambiguous_or_missing_vision_identity": "VISION_INVALID",
            }.get(reason, "VISION_INVALID" if reason.startswith(("unknown_labels:", "unstable_counts:")) else reason),
            "onset_id": weight.onset_id if weight else vision.onset_id if vision else None,
            "latency_trace": vision.evidence.get("latency_trace", {}) if vision else {},
            "vision_candidate_id": vision.candidate_id if vision else None,
            "weight_event_id": weight.event_id if weight else None,
            "trajectory": list(vision.trajectory) if vision else None,
            "label_scores": vision.label_scores if vision else None,
            "vision": vision.evidence if vision else None,
            "weight": {
                "shelf_id": weight.shelf_id,
                "direction": weight.direction.value,
                "before_weight_g": weight.before_weight_g,
                "after_weight_g": weight.after_weight_g,
                "sample_count": weight.sample_count,
            } if weight else None,
        }
