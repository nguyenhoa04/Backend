"""
main.py
-------
Entry point for the Raspberry Pi vending cabinet edge process.

Two modes:
  python main.py           → real mode (UART + backend)
  python main.py --demo    → demo mode (simulated weights, no hardware needed)

Demo mode is useful for graduation project presentations when the hardware
is not present, or for rapid development iteration on a laptop.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from session_controller import SessionController
from weight_monitor import DeltaEvent

# ─────────────────────────────────────────────
# Logging setup
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("main")


# ─────────────────────────────────────────────
# Demo runner
# ─────────────────────────────────────────────

def run_demo() -> None:
    """
    Simulate a complete shopping session without any hardware.

    Uses inject_event() to fire DeltaEvents directly, bypassing the
    rolling-buffer stability window so the demo output is deterministic
    and suitable for presentations.

    Scenario:
        Baseline : 1000 g (shelf fully stocked)
        Event 1  : Pick 1 Orange Juice   → −350 g  → 650 g
        Event 2  : Pick 1 Sandwich       → −200 g  → 450 g
        Event 3  : Put-back Orange Juice → +350 g  → 800 g
        Noise    : +8 g (ignored)
        Checkout : Final cart = {Sandwich ×1}
    """
    print("\n" + "═" * 60)
    print("  DEMO MODE — Smart Grab-and-Go Vending Cabinet")
    print("  No hardware required")
    print("═" * 60 + "\n")

    controller = SessionController(demo_mode=True)

    # ── 1. Session starts (QR scanned and validated) ──────────────
    session_id = "demo-session-001"
    controller.start_session(session_id)
    print("Step 1: Session started.  Baseline weight = 1000 g.")
    _pause("Ready to detect")

    # ── 2. Customer picks Orange Juice (−350 g) ───────────────────
    print("Step 2: Customer picks Orange Juice — weight falls to 650 g (Δ = −350 g)…")
    controller.inject_event(DeltaEvent(1000.0, 650.0))
    _pause("After pick-up")
    controller.cart.print_receipt()

    # ── 3. Customer picks Sandwich (−200 g) ───────────────────────
    print("Step 3: Customer picks Sandwich — weight falls to 450 g (Δ = −200 g)…")
    controller.inject_event(DeltaEvent(650.0, 450.0))
    _pause("After pick-up")
    controller.cart.print_receipt()

    # ── 4. Customer puts back Orange Juice (+350 g) ────────────────
    print("Step 4: Customer returns Orange Juice — weight rises to 800 g (Δ = +350 g)…")
    controller.inject_event(DeltaEvent(450.0, 800.0))
    _pause("After put-back")
    controller.cart.print_receipt()

    # ── 5. Put-back item NOT in cart (Water Bottle, +520 g) ─────────
    print("Step 5: Attempt put-back of Water Bottle (never picked up, Δ = +520 g)…")
    controller.inject_event(DeltaEvent(800.0, 1320.0))
    _pause("Attempted put-back — should be ignored")
    controller.cart.print_receipt()

    # ── 6. Noise (tiny fluctuation +8 g) ─────────────────────────
    print("Step 6: Noise — tiny fluctuation +8 g (should be UNCERTAIN, no change)…")
    controller.inject_event(DeltaEvent(800.0, 808.0))
    _pause("After noise")

    # ── 7. Door closes → finalize ─────────────────────────────────
    print("Step 7: Door closes — finalising session (HTTP POST skipped)…")
    payload = controller.cart.to_payload(session_id)
    controller.cart.print_receipt()

    print("Finalise-cart payload that would be sent to backend:")
    import json
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    controller.cancel_session()   # skip actual HTTP call in demo
    print("\n✅  Demo complete.")


# ─────────────────────────────────────────────
# Real mode
# ─────────────────────────────────────────────

def run_real(backend_url: str, serial_port: str) -> None:
    """
    Real mode: connect to hardware and backend.

    Door-close detection is simulated here by waiting for ENTER key press.
    In production, replace with a GPIO reed-switch interrupt.
    """
    controller = SessionController(
        backend_url=backend_url,
        serial_port=serial_port,
        demo_mode=False,
    )

    print(f"Backend: {backend_url}")
    print(f"Serial:  {serial_port}")

    while True:
        session_id = input("\nEnter session_id (or 'q' to quit): ").strip()
        if session_id.lower() == "q":
            break

        controller.start_session(session_id)
        print("Session active.  Press ENTER when door closes…")
        input()

        success = controller.end_session()
        if success:
            print("✅  Cart sent to backend successfully.")
        else:
            print("❌  Failed to send cart.  Check network / logs.")


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def _pause(label: str, secs: float = 0.3) -> None:
    print(f"  ↳ {label}\n")
    time.sleep(secs)



# ─────────────────────────────────────────────
# CLI entry point
# ─────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Smart Grab-and-Go Vending Cabinet — Raspberry Pi edge process"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in demo mode with simulated weights (no hardware required)",
    )
    parser.add_argument(
        "--backend",
        default="http://192.168.1.100:8000",
        help="FastAPI backend base URL (real mode only)",
    )
    parser.add_argument(
        "--port",
        default="/dev/ttyUSB0",
        help="Serial port for ESP32 UART (real mode only)",
    )
    args = parser.parse_args()

    if args.demo:
        run_demo()
    else:
        run_real(args.backend, args.port)


if __name__ == "__main__":
    main()
