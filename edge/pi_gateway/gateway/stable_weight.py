from __future__ import annotations

import logging
import time
from collections import deque

from .config import Settings
from .models import Confidence, Direction, WeightDetection
from .product_catalog import CatalogMatch, ProductCatalog
from .temp_cart import TempCart


logger = logging.getLogger(__name__)


class StableWeightEngine:
    """Turns raw load-cell readings into pickup / put-back detections.

    A reading only counts once `stable_window_size` consecutive samples stay within
    `stable_max_spread_g`. Each detection is measured against the previous stable weight.
    """

    def __init__(self, settings: Settings, catalog: ProductCatalog) -> None:
        self._settings = settings
        self._catalog = catalog
        self._buffer: deque[float] = deque(maxlen=settings.stable_window_size)
        self._reference_weight_g: float | None = None
        self._baseline_weight_g: float | None = None
        self._current_stable_weight_g: float | None = None
        self._last_detection_at = 0.0
        self._is_stable = False

    @property
    def current_stable_weight_g(self) -> float | None:
        return self._current_stable_weight_g

    @property
    def baseline_weight_g(self) -> float | None:
        return self._baseline_weight_g

    @property
    def is_weight_stable(self) -> bool:
        return self._is_stable

    def reset(self, initial_baseline_g: float | None = None) -> None:
        self._buffer.clear()
        self._reference_weight_g = initial_baseline_g
        self._baseline_weight_g = initial_baseline_g
        self._current_stable_weight_g = initial_baseline_g
        self._last_detection_at = 0.0
        self._is_stable = False

    def process_weight(self, weight_g: float, cart: TempCart) -> WeightDetection | None:
        self._buffer.append(weight_g)
        stable_weight = self._compute_stable_weight()
        if stable_weight is None:
            self._is_stable = False
            return None

        self._is_stable = True
        self._current_stable_weight_g = stable_weight

        if self._baseline_weight_g is None:
            self._baseline_weight_g = stable_weight

        if self._reference_weight_g is None:
            self._reference_weight_g = stable_weight
            return None

        delta_g = round(stable_weight - self._reference_weight_g, 2)
        if abs(delta_g) < self._settings.min_significant_delta_g:
            return None

        if abs(delta_g) > self._settings.max_delta_g:
            logger.warning("Ignoring implausible weight delta %.2fg", delta_g)
            self._reference_weight_g = stable_weight
            return _uncertain(Direction.UNCERTAIN, delta_g, "delta_above_max_threshold")

        now = time.monotonic()
        if now - self._last_detection_at < self._settings.detection_cooldown_seconds:
            return None

        detection = self._build_detection(delta_g=delta_g, cart=cart)
        self._reference_weight_g = stable_weight
        self._last_detection_at = now
        return detection

    def _compute_stable_weight(self) -> float | None:
        if len(self._buffer) < self._settings.stable_window_size:
            return None

        readings = list(self._buffer)
        if max(readings) - min(readings) > self._settings.stable_max_spread_g:
            return None

        return round(sum(readings) / len(readings), 2)

    def _build_detection(self, delta_g: float, cart: TempCart) -> WeightDetection:
        abs_delta = abs(delta_g)
        direction = Direction.PICKUP if delta_g < 0 else Direction.PUT_BACK

        if abs_delta < self._settings.min_noise_delta_g:
            return _uncertain(direction, delta_g, "below_noise_threshold")

        if direction == Direction.PICKUP:
            match = self._catalog.find_best_match(
                abs_delta_g=abs_delta,
                max_quantity=self._settings.max_match_quantity,
            )
            return _to_detection(direction, delta_g, match)

        # A put-back can only return something that is currently in the cart.
        candidate_products = [
            product
            for item in cart.items()
            if item.quantity > 0 and (product := self._catalog.get_by_sku(item.sku))
        ]
        if not candidate_products:
            return _uncertain(direction, delta_g, "put_back_with_empty_cart")

        match = self._catalog.find_best_match(
            abs_delta_g=abs_delta,
            max_quantity=self._settings.max_match_quantity,
            candidate_products=candidate_products,
        )
        if match and cart.quantity_of(match.product.sku) < match.quantity:
            match = None
        return _to_detection(direction, delta_g, match)


def _uncertain(direction: str, delta_g: float, reason: str) -> WeightDetection:
    return WeightDetection(
        direction=direction,
        confidence=Confidence.UNCERTAIN,
        delta_g=delta_g,
        matched_weight_g=None,
        residual_g=None,
        reason=reason,
    )


def _to_detection(direction: str, delta_g: float, match: CatalogMatch | None) -> WeightDetection:
    if match is None:
        return _uncertain(direction, delta_g, "no_catalog_match")

    product = match.product
    confidence = Confidence.HIGH if match.residual_g <= product.tolerance_grams / 2.0 else Confidence.LOW
    return WeightDetection(
        direction=direction,
        confidence=confidence,
        delta_g=delta_g,
        matched_weight_g=product.unit_weight_grams * match.quantity,
        residual_g=match.residual_g,
        reason="catalog_match",
        sku=product.sku,
        product_name=product.name,
        product_id=product.product_id,
        unit_price=product.unit_price,
        quantity=match.quantity,
    )
