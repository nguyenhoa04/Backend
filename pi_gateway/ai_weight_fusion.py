from __future__ import annotations

import logging
from collections.abc import Callable

from models import ProductCatalogItem, WeightDetection
from product_catalog import ProductCatalog
from temp_cart import TempCart
from vision_runner import AiObservationStore


logger = logging.getLogger(__name__)


class AiWeightFusion:
    def __init__(
        self,
        *,
        catalog: ProductCatalog,
        observations: AiObservationStore,
        observation_ttl_seconds: float,
        max_match_quantity: int,
        reset_motion_state: Callable[[], None] | None = None,
    ) -> None:
        self._catalog = catalog
        self._observations = observations
        self._observation_ttl_seconds = observation_ttl_seconds
        self._max_match_quantity = max(1, max_match_quantity)
        self._reset_motion_state = reset_motion_state

    def fuse(self, detection: WeightDetection, cart: TempCart) -> WeightDetection:
        if detection.direction not in {"pickup", "put_back"}:
            return detection

        observations = [
            observation
            for observation in self._observations.recent(self._observation_ttl_seconds)
            if observation.motion_confirmed
            and observation.motion_direction in {None, detection.direction}
        ]
        if not observations:
            cart_fallback = self._unique_cart_weight_put_back(detection, cart)
            if cart_fallback is not None:
                return cart_fallback
            return self._uncertain(detection, "ai_observation_missing_or_stale")

        candidates = self._compatible_candidates(detection, cart, observations)
        if not candidates:
            cart_fallback = self._unique_cart_weight_put_back(detection, cart)
            if cart_fallback is not None:
                return cart_fallback
            latest = observations[-1]
            product = self._catalog.get_by_ai_class(latest.label)
            if product is None:
                logger.warning("AI label is not mapped to a product | label=%s", latest.label)
                return self._uncertain(detection, "ai_label_not_mapped")
            quantity, residual_g = self._best_quantity(
                abs_delta_g=abs(detection.delta_g),
                unit_weight_g=product.unit_weight_grams,
            )
            logger.warning(
                "AI/weight mismatch | label=%s | sku=%s | delta=%.2fg | residual=%.2fg",
                latest.label,
                product.sku,
                detection.delta_g,
                residual_g,
            )
            return self._uncertain(detection, "ai_weight_mismatch")

        observation, product, quantity, residual_g = self._select_candidate(candidates)

        # Observations describe the completed physical action. Clear the
        # window so stale frames cannot be reused for the next cart event.
        self._observations.clear()
        logger.info(
            "AI/weight fusion accepted | direction=%s | label=%s | sku=%s | "
            "confidence=%.3f | delta=%.2fg | residual=%.2fg | quantity=%d",
            detection.direction,
            observation.label,
            product.sku,
            observation.confidence,
            detection.delta_g,
            residual_g,
            quantity,
        )
        return WeightDetection(
            direction=detection.direction,
            confidence="high",
            delta_g=detection.delta_g,
            matched_weight_g=product.unit_weight_grams * quantity,
            residual_g=round(residual_g, 2),
            reason="ai_weight_fusion",
            sku=product.sku,
            product_name=product.name,
            product_id=product.product_id,
            unit_price=product.unit_price,
            quantity=quantity,
        )

    def reset(self) -> None:
        self._observations.clear()
        if self._reset_motion_state is not None:
            self._reset_motion_state()

    def _compatible_candidates(self, detection, cart, observations):
        candidates = []
        motion_event_counts: dict[str, int] = {}
        for observation in observations:
            if observation.motion_event_id is None:
                continue
            product = self._catalog.get_by_ai_class(observation.label)
            if product is not None:
                motion_event_counts[product.sku] = (
                    motion_event_counts.get(product.sku, 0) + 1
                )
        for observation in observations:
            product = self._catalog.get_by_ai_class(observation.label)
            if product is None:
                continue
            quantity, residual_g = self._best_quantity(
                abs_delta_g=abs(detection.delta_g),
                unit_weight_g=product.unit_weight_grams,
            )
            if residual_g > product.tolerance_grams * quantity:
                continue
            # In tracking mode every physical crossing has an event ID. Never
            # infer two items from one merged/large box merely because the
            # loadcell delta is close to two unit weights.
            if (
                observation.motion_event_id is not None
                and motion_event_counts.get(product.sku, 0) < quantity
            ):
                continue
            if detection.direction == "put_back" and cart.quantity_of(product.sku) < quantity:
                continue
            candidates.append((observation, product, quantity, residual_g))
        return candidates

    def _unique_cart_weight_put_back(
        self,
        detection: WeightDetection,
        cart: TempCart,
    ) -> WeightDetection | None:
        """Accept a return without a fresh frame only when cart+weight is unique.

        A product often leaves the camera view while it is being placed back.
        Falling back unconditionally would confuse similar-weight cans, so the
        fallback is allowed only when exactly one SKU currently in the cart can
        explain the positive weight delta within its configured tolerance.
        """

        if detection.direction != "put_back":
            return None

        matches: dict[str, tuple[ProductCatalogItem, int, float]] = {}
        abs_delta_g = abs(detection.delta_g)
        for cart_item in cart.items():
            product = self._catalog.get_by_sku(cart_item.sku)
            if product is None:
                continue
            best: tuple[int, float] | None = None
            max_quantity = min(self._max_match_quantity, cart_item.quantity)
            for quantity in range(1, max_quantity + 1):
                residual_g = abs(abs_delta_g - product.unit_weight_grams * quantity)
                if residual_g > product.tolerance_grams * quantity:
                    continue
                candidate = (quantity, residual_g)
                if best is None or (candidate[1], candidate[0]) < (best[1], best[0]):
                    best = candidate
            if best is not None:
                matches[product.sku] = (product, best[0], best[1])

        if len(matches) != 1:
            if len(matches) > 1:
                logger.warning(
                    "Cart/weight put-back fallback is ambiguous | delta=%.2fg | skus=%s",
                    detection.delta_g,
                    sorted(matches),
                )
            return None

        product, quantity, residual_g = next(iter(matches.values()))
        self._observations.clear()
        logger.info(
            "Cart/weight put-back accepted without fresh AI frame | sku=%s | "
            "delta=%.2fg | residual=%.2fg | quantity=%d",
            product.sku,
            detection.delta_g,
            residual_g,
            quantity,
        )
        return WeightDetection(
            direction="put_back",
            confidence="high",
            delta_g=detection.delta_g,
            matched_weight_g=product.unit_weight_grams * quantity,
            residual_g=round(residual_g, 2),
            reason="cart_weight_put_back",
            sku=product.sku,
            product_name=product.name,
            product_id=product.product_id,
            unit_price=product.unit_price,
            quantity=quantity,
        )

    @staticmethod
    def _select_candidate(candidates):
        # Vote by compatible AI frames first. Confidence and recency break ties;
        # weight residual is deliberately last because similar cans overlap.
        label_counts: dict[str, int] = {}
        for observation, product, _, _ in candidates:
            label_counts[product.sku] = label_counts.get(product.sku, 0) + 1
        return max(
            candidates,
            key=lambda candidate: (
                label_counts[candidate[1].sku],
                candidate[0].confidence,
                candidate[0].observed_at_monotonic,
                -candidate[3],
            ),
        )

    def _best_quantity(self, *, abs_delta_g: float, unit_weight_g: float) -> tuple[int, float]:
        candidates = [
            (quantity, abs(abs_delta_g - unit_weight_g * quantity))
            for quantity in range(1, self._max_match_quantity + 1)
        ]
        return min(candidates, key=lambda item: (item[1], item[0]))

    @staticmethod
    def _uncertain(detection: WeightDetection, reason: str) -> WeightDetection:
        return WeightDetection(
            direction=detection.direction,
            confidence="uncertain",
            delta_g=detection.delta_g,
            matched_weight_g=None,
            residual_g=None,
            reason=reason,
        )
