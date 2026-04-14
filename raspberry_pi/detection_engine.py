"""
detection_engine.py
--------------------
Converts DeltaEvents into structured DetectionResults.

Pick-up logic : match abs_delta against the full product catalog.
Put-back logic: match abs_delta FIRST against items already in the cart.
                Only falls back to the catalog if no cart match is found,
                and in that case returns UNCERTAIN (no cart mutation).

Confidence levels:
    HIGH      → residual ≤ tolerance / 2  — apply to cart immediately
    LOW       → residual ≤ tolerance      — apply but log a warning
    UNCERTAIN → no match within tolerance — do NOT modify cart
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from product_catalog import (
    CATALOG,
    CatalogCandidate,
    Product,
    find_candidates,
)
from weight_monitor import DeltaEvent, MIN_DELTA_G

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Confidence
# ─────────────────────────────────────────────

class Confidence(str, Enum):
    HIGH      = "high"
    LOW       = "low"
    UNCERTAIN = "uncertain"


# ─────────────────────────────────────────────
# DetectionResult
# ─────────────────────────────────────────────

@dataclass
class DetectionResult:
    direction:  str                # "PICKUP" | "PUTBACK"
    product:    Optional[Product]
    quantity:   int
    confidence: Confidence
    residual:   float              # grams from perfect match
    abs_delta:  float              # the raw weight change

    @property
    def is_actionable(self) -> bool:
        """True when the detection is reliable enough to modify the cart."""
        return self.confidence != Confidence.UNCERTAIN and self.product is not None

    def __str__(self) -> str:
        if self.product:
            return (
                f"DetectionResult({self.direction} | {self.product.name} ×{self.quantity}"
                f" | {self.confidence} | residual={self.residual:.1f}g)"
            )
        return f"DetectionResult({self.direction} | UNCERTAIN | Δ={self.abs_delta:.1f}g)"


# ─────────────────────────────────────────────
# DetectionEngine
# ─────────────────────────────────────────────

class DetectionEngine:
    """
    Stateless matching engine.

    Call  process(event, cart_snapshot)  after every DeltaEvent.
    The engine never touches TempCart directly — the session controller
    does that based on the returned DetectionResult.
    """

    def process(
        self,
        event: DeltaEvent,
        cart_snapshot: list[dict],   # TempCart.items_snapshot()
    ) -> DetectionResult:
        """
        Route event to pick-up or put-back handler.

        Args:
            event:          DeltaEvent from WeightMonitor.
            cart_snapshot:  Current cart contents for put-back matching.
        """
        if event.abs_delta < MIN_DELTA_G:
            # Should already be filtered by WeightMonitor, but belt-and-suspenders
            logger.debug("Ignoring sub-threshold delta %.1f g", event.delta)
            return DetectionResult(
                direction=event.direction,
                product=None,
                quantity=0,
                confidence=Confidence.UNCERTAIN,
                residual=float("inf"),
                abs_delta=event.abs_delta,
            )

        if event.direction == "PICKUP":
            return self._handle_pickup(event.abs_delta)
        else:
            return self._handle_putback(event.abs_delta, cart_snapshot)

    # ── Pick-up ───────────────────────────────

    def _handle_pickup(self, abs_delta: float) -> DetectionResult:
        """Weight ↓ → search full catalog for best match."""
        logger.info("Processing PICKUP | Δ=%.1f g", abs_delta)
        candidates = find_candidates(abs_delta, products=CATALOG)
        return self._build_result("PICKUP", abs_delta, candidates)

    # ── Put-back ──────────────────────────────

    def _handle_putback(
        self,
        abs_delta: float,
        cart_snapshot: list[dict],
    ) -> DetectionResult:
        """
        Weight ↑ → try to match against items ALREADY in the cart first.

        Rationale: a customer can only put back something they picked up.
        Matching only cart items prevents false attribution of products
        never touched by this customer.
        """
        logger.info("Processing PUTBACK | Δ=%.1f g", abs_delta)

        if not cart_snapshot:
            logger.info("PUTBACK: cart is empty — nothing to put back")
            return self._uncertain("PUTBACK", abs_delta)

        # Build Product objects from the cart snapshot so we can reuse find_candidates
        cart_products = self._products_from_snapshot(cart_snapshot)
        candidates = find_candidates(abs_delta, products=cart_products)

        if candidates:
            # Further guard: quantity must not exceed what's in the cart
            filtered = [
                c for c in candidates
                if c.quantity <= self._qty_in_snapshot(cart_snapshot, c.product.sku)
            ]
            if filtered:
                return self._build_result("PUTBACK", abs_delta, filtered)

        # No cart match → do NOT fall back to full catalog for cart mutations
        logger.warning(
            "PUTBACK: Δ=%.1f g matched nothing in cart — event ignored", abs_delta
        )
        return self._uncertain("PUTBACK", abs_delta)

    # ── Shared builder ────────────────────────

    @staticmethod
    def _build_result(
        direction: str,
        abs_delta: float,
        candidates: list[CatalogCandidate],
    ) -> DetectionResult:
        if not candidates:
            logger.info("%s: no match found for Δ=%.1f g", direction, abs_delta)
            return DetectionResult(
                direction=direction,
                product=None,
                quantity=0,
                confidence=Confidence.UNCERTAIN,
                residual=float("inf"),
                abs_delta=abs_delta,
            )

        best = candidates[0]
        half_tol = best.product.tolerance_grams / 2.0
        confidence = (
            Confidence.HIGH if best.residual <= half_tol else Confidence.LOW
        )

        logger.info(
            "%s: %s ×%d | residual=%.1f g | confidence=%s",
            direction, best.product.name, best.quantity,
            best.residual, confidence.value,
        )
        return DetectionResult(
            direction=direction,
            product=best.product,
            quantity=best.quantity,
            confidence=confidence,
            residual=best.residual,
            abs_delta=abs_delta,
        )

    @staticmethod
    def _uncertain(direction: str, abs_delta: float) -> DetectionResult:
        return DetectionResult(
            direction=direction,
            product=None,
            quantity=0,
            confidence=Confidence.UNCERTAIN,
            residual=float("inf"),
            abs_delta=abs_delta,
        )

    # ── Snapshot helpers ──────────────────────

    @staticmethod
    def _products_from_snapshot(snapshot: list[dict]) -> list[Product]:
        return [
            Product(
                sku=item["sku"],
                name=item["name"],
                unit_price=item["unit_price"],
                unit_weight_grams=item["unit_weight_grams"],
                tolerance_grams=_get_catalog_tolerance(item["sku"]),
            )
            for item in snapshot
        ]

    @staticmethod
    def _qty_in_snapshot(snapshot: list[dict], sku: str) -> int:
        for item in snapshot:
            if item["sku"] == sku:
                return item["quantity"]
        return 0


def _get_catalog_tolerance(sku: str) -> float:
    """Retrieve tolerance_grams from CATALOG by SKU (fallback to 20 g)."""
    for p in CATALOG:
        if p.sku == sku:
            return p.tolerance_grams
    return 20.0


# ─────────────────────────────────────────────
# Self-test
# ─────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    from weight_monitor import DeltaEvent

    engine = DetectionEngine()

    cases = [
        ("Pick OJ",            DeltaEvent(1000.0,  650.0), []),
        ("Pick 2 OJ",          DeltaEvent(1000.0,  300.0), []),
        ("Pick Sandwich",      DeltaEvent(650.0,   450.0), []),
        ("Put-back OJ (in)",   DeltaEvent(450.0,   800.0),
            [{"sku":"OJ-330","name":"OJ","unit_price":25000,"unit_weight_grams":350,"quantity":1}]),
        ("Put-back OJ (out)",  DeltaEvent(450.0,   800.0), []),  # not in cart
        ("Noise +8g",          DeltaEvent(800.0,   808.0), []),
        ("Unknown delta 999g", DeltaEvent(1000.0,    1.0), []),
    ]

    print(f"\n{'Case':<25} {'Result'}")
    print("-" * 70)
    for label, ev, snap in cases:
        r = engine.process(ev, snap)
        print(f"  {label:<23} {r}")
