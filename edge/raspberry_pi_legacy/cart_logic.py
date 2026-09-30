"""
cart_logic.py
-------------
Temporary in-memory shopping cart for one vending session.

No payment logic lives here – this is purely a pre-checkout accumulator.
The cart is reset at session start and serialised to a payload at checkout.
"""

from __future__ import annotations

import logging
from typing import Any

from product_catalog import Product

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# TempCart
# ─────────────────────────────────────────────

class TempCart:
    """
    Tracks items picked up during the door-open phase of one session.

    Internal structure:
        { sku: { sku, name, unit_price, unit_weight_grams, quantity } }

    The dict is keyed by SKU so add/remove are O(1) regardless of catalog size.
    """

    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        self._uncertain_events: int = 0

    # ── Mutation ──────────────────────────────

    def add(self, product: Product, quantity: int = 1) -> None:
        """Add `quantity` units of product.  Accumulates if SKU already present."""
        if quantity <= 0:
            logger.warning("add() called with qty=%d — ignored", quantity)
            return

        sku = product.sku
        if sku in self._items:
            self._items[sku]["quantity"] += quantity
        else:
            self._items[sku] = {
                "sku": product.sku,
                "name": product.name,
                "unit_price": product.unit_price,
                "unit_weight_grams": product.unit_weight_grams,
                "quantity": quantity,
            }
        logger.info(
            "CART ＋ %s ×%d  |  total qty=%d  |  cart: %s",
            product.name, quantity, self._items[sku]["quantity"], self.summary(),
        )

    def remove(self, sku: str, quantity: int = 1) -> bool:
        """
        Remove `quantity` units of sku.

        Returns:
            True  – item existed; quantity reduced (or entry deleted when qty → 0).
            False – sku was not in cart; caller should log a warning.
        """
        if sku not in self._items:
            logger.warning("CART putback ignored: SKU '%s' not in cart", sku)
            return False
        if quantity <= 0:
            logger.warning("remove() called with qty=%d — ignored", quantity)
            return False

        self._items[sku]["quantity"] -= quantity
        remaining = self._items[sku]["quantity"]

        if remaining <= 0:
            name = self._items[sku]["name"]
            del self._items[sku]
            logger.info("CART － %s ×%d  |  item removed from cart", name, quantity)
        else:
            logger.info(
                "CART － %s ×%d  |  remaining qty=%d  |  cart: %s",
                self._items[sku]["name"], quantity, remaining, self.summary(),
            )
        return True

    def increment_uncertain(self) -> None:
        """Track uncertain detection events for the backend payload."""
        self._uncertain_events += 1

    def reset(self) -> None:
        """Clear all state.  Call at session start and after successful checkout."""
        self._items.clear()
        self._uncertain_events = 0
        logger.info("CART RESET — ready for new session")

    # ── Queries ───────────────────────────────

    def has(self, sku: str) -> bool:
        """Return True if SKU is currently in the cart."""
        return sku in self._items

    def quantity_of(self, sku: str) -> int:
        """Return current quantity of a SKU (0 if absent)."""
        return self._items.get(sku, {}).get("quantity", 0)

    def is_empty(self) -> bool:
        return len(self._items) == 0

    def items_snapshot(self) -> list[dict[str, Any]]:
        """
        Return a shallow copy of all cart entries.
        Used by the detection engine to build the 'put-back' candidate list
        without holding a live reference to internal state.
        """
        return [dict(v) for v in self._items.values()]

    def total_price(self) -> int:
        return sum(v["unit_price"] * v["quantity"] for v in self._items.values())

    def summary(self) -> str:
        if not self._items:
            return "(empty)"
        parts = [f"{v['name']}×{v['quantity']}" for v in self._items.values()]
        return ", ".join(parts)

    # ── Serialisation ─────────────────────────

    def to_payload(self, session_id: str) -> dict[str, Any]:
        """
        Produce the finalize-cart JSON body expected by FastAPI.

        Shape:
            {
              "session_id": "...",
              "source": "raspberry_pi_weight",
              "uncertain_events": 0,
              "items": [
                { "sku": "OJ-330", "name": "...", "unit_price": 25000, "quantity": 2 },
                ...
              ]
            }
        """
        return {
            "session_id": session_id,
            "source": "raspberry_pi_weight",
            "uncertain_events": self._uncertain_events,
            "items": [
                {
                    "sku": v["sku"],
                    "name": v["name"],
                    "unit_price": v["unit_price"],
                    "quantity": v["quantity"],
                }
                for v in self._items.values()
            ],
        }

    # ── Debug / display ───────────────────────

    def print_receipt(self) -> None:
        """Print a human-readable cart receipt to stdout."""
        print("\n" + "─" * 40)
        print(f"  TEMP CART ({len(self._items)} line(s))")
        print("─" * 40)
        if self.is_empty():
            print("  (empty)")
        else:
            for v in self._items.values():
                line_total = v["unit_price"] * v["quantity"]
                print(f"  {v['name']:<22} ×{v['quantity']}  {line_total:>8,}")
        print("─" * 40)
        print(f"  TOTAL:                       {self.total_price():>8,}")
        print(f"  Uncertain events: {self._uncertain_events}")
        print("─" * 40 + "\n")

    def __repr__(self) -> str:
        return f"TempCart({self.summary()})"


# ─────────────────────────────────────────────
# Quick self-test
# ─────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    from product_catalog import get_by_sku

    cart = TempCart()
    oj = get_by_sku("OJ-330")
    sw = get_by_sku("SW-200")

    print("=== TempCart self-test ===")
    cart.add(oj, 2)
    cart.add(sw, 1)
    cart.print_receipt()

    print("Removing 1 OJ (put-back)...")
    cart.remove("OJ-330", 1)
    cart.print_receipt()

    print("Trying to remove item not in cart...")
    cart.remove("WB-500", 1)

    print(f"\nPayload:\n{cart.to_payload('sess-demo-001')}")
