"""Turn camera shelf counts into cart quantities, cross-checked against the load cell.

The camera answers *what* left the shelf: taken = counts when the session started - counts now.
The load cell answers *whether that is plausible*: the products the camera says were taken must
weigh about as much as the shelf actually lost. A mismatch usually means the camera is wrong
(occluded bottle, dark frame after the door closed), so that reading is rejected and the cart
keeps its last accepted state. Labels that appeared on the shelf do not suspend the check.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import ProductCatalogItem
from .product_catalog import ProductCatalog


class ReconcileStatus:
    APPLIED = "applied"
    WEIGHT_MISMATCH = "weight_mismatch"
    EMPTY_VIEW = "empty_view"


@dataclass(frozen=True)
class ReconcileOutcome:
    status: str
    # sku -> quantity the cart should hold (only meaningful when status is APPLIED)
    quantities: dict[str, int] = field(default_factory=dict)
    # labels the camera saw leave the shelf but that have no product in the catalog
    unknown_labels: dict[str, int] = field(default_factory=dict)
    # labels that appeared on the shelf (more than at session start)
    appeared: dict[str, int] = field(default_factory=dict)
    expected_removed_g: float | None = None
    actual_removed_g: float | None = None
    allowed_error_g: float | None = None

    @property
    def applied(self) -> bool:
        return self.status == ReconcileStatus.APPLIED


class VisionCartReconciler:
    def __init__(self, catalog: ProductCatalog, *, weight_check: bool = True, weight_slack_g: float = 30.0) -> None:
        self._catalog = catalog
        self._weight_check = weight_check
        self._weight_slack_g = weight_slack_g

    def products_for(self, quantities: dict[str, int]) -> list[tuple[ProductCatalogItem, int]]:
        return [(product, qty) for sku, qty in quantities.items() if (product := self._catalog.get_by_sku(sku))]

    def reconcile(
        self,
        baseline_counts: dict[str, int],
        current_counts: dict[str, int],
        *,
        removed_weight_g: float | None,
    ) -> ReconcileOutcome:
        quantities: dict[str, int] = {}
        unknown: dict[str, int] = {}
        appeared: dict[str, int] = {}
        taken_products: list[tuple[ProductCatalogItem, int]] = []

        for label in sorted(set(baseline_counts) | set(current_counts)):
            delta = baseline_counts.get(label, 0) - current_counts.get(label, 0)
            if delta < 0:
                appeared[label] = -delta
                continue
            if delta == 0:
                continue
            product = self._catalog.get_by_vision_label(label)
            if product is None:
                unknown[label] = delta
                continue
            quantities[product.sku] = quantities.get(product.sku, 0) + delta
            taken_products.append((product, delta))

        expected, allowed = self._expected_weight(taken_products)
        # Labels that appeared are almost always bottles the baseline missed (occluded), so they are
        # not billed and add no weight: the products the camera says were taken must still account
        # for the whole drop. Skipping the check here would let an occluded baseline plus a
        # misclassified bottle bill a product nobody took. Only a taken label with no product
        # (unknown weight) makes the reading impossible to check.
        can_check = (
            self._weight_check
            and removed_weight_g is not None
            and expected is not None
            and not unknown
        )
        weight_ok = can_check and abs(expected - removed_weight_g) <= allowed

        status = ReconcileStatus.APPLIED
        if can_check and not weight_ok:
            status = ReconcileStatus.WEIGHT_MISMATCH
        elif not current_counts and baseline_counts and not weight_ok:
            # Nothing detected at all: far more often a dark/blocked camera than an emptied shelf.
            status = ReconcileStatus.EMPTY_VIEW

        if status != ReconcileStatus.APPLIED:
            return ReconcileOutcome(
                status=status,
                unknown_labels=unknown,
                appeared=appeared,
                expected_removed_g=expected,
                actual_removed_g=removed_weight_g,
                allowed_error_g=allowed,
            )

        return ReconcileOutcome(
            status=ReconcileStatus.APPLIED,
            quantities=quantities,
            unknown_labels=unknown,
            appeared=appeared,
            expected_removed_g=expected,
            actual_removed_g=removed_weight_g,
            allowed_error_g=allowed,
        )

    def _expected_weight(self, taken: list[tuple[ProductCatalogItem, int]]) -> tuple[float | None, float]:
        """Expected weight removed and allowed error; None when some product has no configured weight."""
        if any(product.unit_weight_grams <= 0 for product, _ in taken):
            return None, 0.0
        expected = sum(product.unit_weight_grams * qty for product, qty in taken)
        allowed = sum(product.tolerance_grams * qty for product, qty in taken) + self._weight_slack_g
        return round(expected, 2), round(allowed, 2)
