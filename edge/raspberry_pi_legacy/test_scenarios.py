"""
test_scenarios.py
-----------------
Automated unit-style tests for the temp cart detection logic.

Run with:
    python test_scenarios.py

All inputs are simulated — no ESP32, no backend, no serial port required.
Each test prints PASS / FAIL so you can run this as a pre-demo smoke test.
"""

from __future__ import annotations

import logging
from weight_monitor import DeltaEvent
from cart_logic import TempCart
from detection_engine import DetectionEngine, Confidence

logging.basicConfig(level=logging.WARNING)  # suppress info during tests

engine = DetectionEngine()


# ─────────────────────────────────────────────
# Test helpers
# ─────────────────────────────────────────────

class TestRunner:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0

    def check(self, label: str, condition: bool) -> None:
        status = "PASS ✓" if condition else "FAIL ✗"
        print(f"  [{status}]  {label}")
        if condition:
            self.passed += 1
        else:
            self.failed += 1

    def summary(self) -> None:
        total = self.passed + self.failed
        print(f"\n{'─'*50}")
        print(f"  Results: {self.passed}/{total} passed", end="")
        print("  ✅" if self.failed == 0 else "  ❌")
        print(f"{'─'*50}\n")


def make_cart(*skus_and_qtys) -> tuple[TempCart, list[dict]]:
    """Quick helper: make a TempCart pre-filled with (sku, qty) pairs."""
    from product_catalog import get_by_sku
    cart = TempCart()
    for sku, qty in skus_and_qtys:
        p = get_by_sku(sku)
        if p:
            cart.add(p, qty)
    return cart, cart.items_snapshot()


runner = TestRunner()


# ─────────────────────────────────────────────
# Scenario 1 — Pick up 1 Ovaltine
# ─────────────────────────────────────────────
print("\n── Scenario 1: Pick 1 Ovaltine (Δ = −183 g) ──")
cart, snap = make_cart()
ev = DeltaEvent(1000.0, 817.0)
r = engine.process(ev, snap)
runner.check("direction == PICKUP",          r.direction == "PICKUP")
runner.check("product is ovaltine",          r.product and r.product.sku == "ovaltine")
runner.check("quantity == 1",                r.quantity == 1)
runner.check("confidence is HIGH or LOW",    r.confidence in (Confidence.HIGH, Confidence.LOW))
runner.check("is_actionable == True",        r.is_actionable)


# ─────────────────────────────────────────────
# Scenario 2 — Pick up 2 Ovaltine at once
# ─────────────────────────────────────────────
print("\n── Scenario 2: Pick 2 Ovaltine at once (Δ = −366 g) ──")
cart, snap = make_cart()
ev = DeltaEvent(1000.0, 634.0)
r = engine.process(ev, snap)
runner.check("direction == PICKUP",  r.direction == "PICKUP")
runner.check("product is ovaltine", r.product and r.product.sku == "ovaltine")
runner.check("quantity == 2",        r.quantity == 2)
runner.check("is_actionable",        r.is_actionable)


# ─────────────────────────────────────────────
# Scenario 3 — Put back 1 Ovaltine that IS in cart
# ─────────────────────────────────────────────
print("\n── Scenario 3: Put-back 1 Ovaltine (was in cart) (Δ = +183 g) ──")
cart, snap = make_cart(("ovaltine", 1))
ev = DeltaEvent(817.0, 1000.0)
r = engine.process(ev, snap)
runner.check("direction == PUTBACK",  r.direction == "PUTBACK")
runner.check("product is ovaltine", r.product and r.product.sku == "ovaltine")
runner.check("quantity == 1",         r.quantity == 1)
runner.check("is_actionable",         r.is_actionable)


# ─────────────────────────────────────────────
# Scenario 4 — Pick Milo
# ─────────────────────────────────────────────
print("\n── Scenario 4: Pick 1 Milo (Δ = −110 g) ──")
cart, snap = make_cart()
ev = DeltaEvent(1000.0, 890.0)
r = engine.process(ev, snap)
runner.check("direction == PICKUP",    r.direction == "PICKUP")
runner.check("product is milo",       r.product and r.product.sku == "milo")
runner.check("quantity == 1",          r.quantity == 1)


# ─────────────────────────────────────────────
# Scenario 5 — No meaningful change (noise)
# ─────────────────────────────────────────────
print("\n── Scenario 5: Noise / tiny fluctuation (Δ = +8 g) ──")
cart, snap = make_cart()
ev = DeltaEvent(1000.0, 1008.0)
r = engine.process(ev, snap)
runner.check("is_actionable == False (UNCERTAIN)", not r.is_actionable)


# ─────────────────────────────────────────────
# Scenario 6 — Put back item NEVER in cart
# ─────────────────────────────────────────────
print("\n── Scenario 6: Put-back Vinamilk Chocolate — NOT in cart (Δ = +188 g) ──")
cart, snap = make_cart(("milo", 1))
ev = DeltaEvent(890.0, 1078.0)
r = engine.process(ev, snap)
runner.check("is_actionable == False (not in cart)", not r.is_actionable)


# ─────────────────────────────────────────────
# Scenario 7 — Unknown/unmatched delta
# ─────────────────────────────────────────────
print("\n── Scenario 7: Unknown delta 999 g (no catalog match) ──")
cart, snap = make_cart()
ev = DeltaEvent(1000.0, 1.0)
r = engine.process(ev, snap)
runner.check("is_actionable == False (no match)", not r.is_actionable)
runner.check("confidence is UNCERTAIN",           r.confidence == Confidence.UNCERTAIN)


# ─────────────────────────────────────────────
# Scenario 8 — Cart mutation integration
# ─────────────────────────────────────────────
print("\n── Scenario 8: Integration — pick Ovaltine, pick Milo, put-back Ovaltine ──")
from product_catalog import get_by_sku

cart = TempCart()
ovaltine = get_by_sku("ovaltine")
milo = get_by_sku("milo")

# Pick Ovaltine
r1 = engine.process(DeltaEvent(1000.0, 817.0), cart.items_snapshot())
if r1.is_actionable: cart.add(r1.product, r1.quantity)

# Pick Milo
r2 = engine.process(DeltaEvent(817.0, 707.0), cart.items_snapshot())
if r2.is_actionable: cart.add(r2.product, r2.quantity)

# Put-back Ovaltine
r3 = engine.process(DeltaEvent(707.0, 890.0), cart.items_snapshot())
if r3.is_actionable: cart.remove(r3.product.sku, r3.quantity)

runner.check("Ovaltine not in final cart", not cart.has("ovaltine"))
runner.check("Milo in final cart (×1)", cart.quantity_of("milo") == 1)

cart.print_receipt()


# ─────────────────────────────────────────────
# Scenario 9 — TempCart: remove drops to zero → entry deleted
# ─────────────────────────────────────────────
print("\n── Scenario 9: TempCart remove until empty ──")
cart2 = TempCart()
cart2.add(ovaltine, 1)
cart2.remove("ovaltine", 1)
runner.check("Cart empty after removing last Ovaltine", cart2.is_empty())


# ─────────────────────────────────────────────
# Scenario 10 — to_payload shape
# ─────────────────────────────────────────────
print("\n── Scenario 10: to_payload structure ──")
cart3 = TempCart()
cart3.add(ovaltine, 2)
payload = cart3.to_payload("sess-123")
runner.check("payload has session_id", payload["session_id"] == "sess-123")
runner.check("payload has items list", isinstance(payload["items"], list))
runner.check("first item has sku",     payload["items"][0]["sku"] == "ovaltine")
runner.check("first item qty == 2",    payload["items"][0]["quantity"] == 2)
runner.check("source field present",   payload["source"] == "raspberry_pi_weight")


# ─────────────────────────────────────────────
# Summary
# ─────────────────────────────────────────────
runner.summary()
