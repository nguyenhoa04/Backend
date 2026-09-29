from __future__ import annotations

import logging
import time
from collections import deque

from .config import Settings
from .models import ProductCatalogItem, WeightDetection
from .product_catalog import ProductCatalog
from .temp_cart import TempCart


logger = logging.getLogger(__name__)


class StableWeightEngine:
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
            return WeightDetection(
                direction="uncertain",
                confidence="uncertain",
                delta_g=delta_g,
                matched_weight_g=None,
                residual_g=None,
                reason="delta_above_max_threshold",
            )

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
        spread = max(readings) - min(readings)
        if spread > self._settings.stable_max_spread_g:
            return None

        return round(sum(readings) / len(readings), 2)

    def _build_detection(self, delta_g: float, cart: TempCart) -> WeightDetection:
        abs_delta = abs(delta_g)
        direction = "pickup" if delta_g < 0 else "put_back"

        if abs_delta < self._settings.min_noise_delta_g:
            return WeightDetection(
                direction=direction,
                confidence="uncertain",
                delta_g=delta_g,
                matched_weight_g=None,
                residual_g=None,
                reason="below_noise_threshold",
            )

        if direction == "pickup":
            match = self._catalog.find_best_match(
                abs_delta_g=abs_delta,
                max_quantity=self._settings.max_match_quantity,
            )
            return self._match_to_detection(delta_g, match)

        candidate_products: list[ProductCatalogItem] = []
        for item in cart.items():
            product = self._catalog.get_by_sku(item.sku)
            if product and item.quantity > 0:
                candidate_products.append(product)

        if not candidate_products:
            return WeightDetection(
                direction=direction,
                confidence="uncertain",
                delta_g=delta_g,
                matched_weight_g=None,
                residual_g=None,
                reason="put_back_with_empty_cart",
            )

        match = self._catalog.find_best_match(
            abs_delta_g=abs_delta,
            max_quantity=self._settings.max_match_quantity,
            candidate_products=candidate_products,
        )
        if match and cart.quantity_of(match.product.sku) < match.quantity:
            match = None
        return self._match_to_detection(delta_g, match)

    def _match_to_detection(self, delta_g: float, match) -> WeightDetection:
        direction = "pickup" if delta_g < 0 else "put_back"
        if match is None:
            return WeightDetection(
                direction=direction,
                confidence="uncertain",
                delta_g=delta_g,
                matched_weight_g=None,
                residual_g=None,
                reason="no_catalog_match",
            )

        confidence = "high" if match.residual_g <= (match.product.tolerance_grams / 2.0) else "low"
        return WeightDetection(
            direction=direction,
            confidence=confidence,
            delta_g=delta_g,
            matched_weight_g=match.product.unit_weight_grams * match.quantity,
            residual_g=match.residual_g,
            reason="catalog_match",
            sku=match.product.sku,
            product_name=match.product.name,
            product_id=match.product.product_id,
            unit_price=match.product.unit_price,
            quantity=match.quantity,
        )
