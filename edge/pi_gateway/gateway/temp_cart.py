from __future__ import annotations

import logging
from typing import Any

from .models import ProductCatalogItem, TempCartItem


logger = logging.getLogger(__name__)


class TempCart:
    def __init__(self) -> None:
        self._items: dict[str, TempCartItem] = {}
        self._uncertain_events = 0

    @property
    def uncertain_events(self) -> int:
        return self._uncertain_events

    @property
    def total_quantity(self) -> int:
        return sum(item.quantity for item in self._items.values())

    @property
    def subtotal(self) -> int:
        return sum(item.subtotal for item in self._items.values())

    def items(self) -> list[TempCartItem]:
        return [TempCartItem(**item.__dict__) for item in self._items.values()]

    def clear(self) -> None:
        self._items.clear()
        self._uncertain_events = 0

    def increment_uncertain(self) -> None:
        self._uncertain_events += 1

    def add_item(self, product: ProductCatalogItem, quantity: int = 1) -> None:
        if quantity <= 0:
            return

        item = self._items.get(product.sku)
        if item is None:
            item = TempCartItem(
                sku=product.sku,
                name=product.name,
                unit_price=product.unit_price,
                unit_weight_grams=product.unit_weight_grams,
                quantity=0,
                product_id=product.product_id,
            )
            self._items[product.sku] = item

        item.quantity += quantity
        logger.info("TEMP CART add | %s x%d | qty=%d", product.name, quantity, item.quantity)

    def remove_item(self, sku: str, quantity: int = 1) -> bool:
        if quantity <= 0:
            return False

        item = self._items.get(sku)
        if item is None:
            logger.warning("TEMP CART remove ignored | sku=%s not in cart", sku)
            return False

        item.quantity -= quantity
        if item.quantity <= 0:
            logger.info("TEMP CART remove | %s x%d | item removed", item.name, quantity)
            del self._items[sku]
        else:
            logger.info("TEMP CART remove | %s x%d | qty=%d", item.name, quantity, item.quantity)
        return True

    def set_quantities(self, products: list[tuple[ProductCatalogItem, int]]) -> bool:
        """Replace the cart contents. Returns True if anything changed."""
        target = {product.sku: (product, qty) for product, qty in products if qty > 0}
        current = {sku: item.quantity for sku, item in self._items.items()}
        if current == {sku: qty for sku, (_, qty) in target.items()}:
            return False
        self._items.clear()
        for product, qty in target.values():
            self.add_item(product, qty)
        logger.info("TEMP CART set | %s", {sku: qty for sku, (_, qty) in target.items()} or "empty")
        return True

    def quantity_of(self, sku: str) -> int:
        item = self._items.get(sku)
        return item.quantity if item else 0

    def is_empty(self) -> bool:
        return not self._items

    def snapshot(self) -> list[dict[str, Any]]:
        return [item.to_snapshot_item() for item in self._items.values()]

    def to_finalize_payload(
        self,
        *,
        source: str = "raspberry_pi_weight",
        confidence: float | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        return {
            "items": [item.to_finalize_item() for item in self._items.values()],
            "source": source,
            "confidence": confidence,
            "note": note,
        }

    def to_temp_cart_payload(self, session_id: str, snapshot_version: str) -> dict[str, Any]:
        return {
            "session_id": session_id,
            "snapshot_version": snapshot_version,
            "items": self.snapshot(),
            "total_quantity": self.total_quantity,
        }
