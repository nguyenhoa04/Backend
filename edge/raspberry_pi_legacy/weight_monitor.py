"""
weight_monitor.py
-----------------
Reads weight readings from the ESP32 over UART and detects stable states.

Design choices for Raspberry Pi:
- Uses a background daemon thread (not asyncio) for simplicity and portability.
- Stability is declared when the last N readings are all within ±STABLE_VARIANCE_G.
- Only emits a DeltaEvent when:
    1. Weight has been stable for a full window.
    2. The delta vs the previous stable weight exceeds MIN_DELTA_G.
    3. The cooldown period since the last detection has elapsed.

Helper functions (stable_weight_from_buffer, is_stable, compute_delta) are
importable independently so you can unit-test them without a serial port.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────

SERIAL_PORT: str   = "/dev/ttyUSB0"    # change if Pi sees a different port
BAUD_RATE: int     = 115200

BUFFER_SIZE: int   = 10                # readings in the stability window (~1 s at 100 ms each)
STABLE_VARIANCE_G: float = 5.0         # max allowed spread inside the window (grams)
MIN_DELTA_G: float = 50.0             # minimum delta to count as a pick/put (grams)
MAX_DELTA_G: float = 3_000.0          # sanity cap (corrupt UART frames, physical shock)
COOLDOWN_SECS: float = 2.0            # ignore detections for this long after one fires


# ─────────────────────────────────────────────
# DeltaEvent  (plain data container)
# ─────────────────────────────────────────────

@dataclass
class DeltaEvent:
    """Carries the context of one meaningful weight change."""
    previous_stable: float
    current_stable: float
    timestamp: float = field(default_factory=time.monotonic)

    @property
    def delta(self) -> float:
        """Negative = pick-up.  Positive = put-back."""
        return self.current_stable - self.previous_stable

    @property
    def abs_delta(self) -> float:
        return abs(self.delta)

    @property
    def direction(self) -> str:
        return "PICKUP" if self.delta < 0 else "PUTBACK"

    def __str__(self) -> str:
        return (
            f"DeltaEvent({self.direction} | "
            f"prev={self.previous_stable:.1f}g → "
            f"curr={self.current_stable:.1f}g | "
            f"Δ={self.delta:+.1f}g)"
        )


# ─────────────────────────────────────────────
# Pure helper functions  (unit-testable)
# ─────────────────────────────────────────────

def is_stable(readings: list[float], variance_limit: float = STABLE_VARIANCE_G) -> bool:
    """
    Return True when all readings are within variance_limit of the mean.

    >>> is_stable([1000.0, 1001.5, 999.5, 1000.2, 1000.8])
    True
    >>> is_stable([1000.0, 900.0])
    False
    """
    if not readings:
        return False
    mean = sum(readings) / len(readings)
    return all(abs(r - mean) <= variance_limit for r in readings)


def stable_weight_from_buffer(
    readings: list[float],
    variance_limit: float = STABLE_VARIANCE_G,
) -> Optional[float]:
    """
    Return the mean of `readings` if they are stable, else None.

    >>> stable_weight_from_buffer([750.0, 750.1, 750.2, 749.9, 750.0] * 2)
    750.02
    """
    if not is_stable(readings, variance_limit):
        return None
    return round(sum(readings) / len(readings), 2)


def compute_delta(previous: float, current: float) -> float:
    """Return signed delta.  Negative means weight fell (item picked up)."""
    return current - previous


def is_significant(delta: float, min_delta: float = MIN_DELTA_G) -> bool:
    """Return True when the absolute delta exceeds the noise threshold."""
    return abs(delta) >= min_delta


def is_plausible(delta: float, max_delta: float = MAX_DELTA_G) -> bool:
    """Return True when the delta is within the physical plausibility limit."""
    return abs(delta) <= max_delta


def parse_weight_line(raw: str) -> Optional[float]:
    """
    Parse one UART text line from the ESP32 into a float gram value.

    Handles formats:
        "752.3"
        "WEIGHT:752.3"
        "W: 752.3 g"

    Returns None on bad data so the caller can silently skip it.
    """
    raw = raw.strip()
    # strip common prefixes the ESP32 firmware might emit
    for prefix in ("WEIGHT:", "W:", "w:"):
        if raw.upper().startswith(prefix.upper()):
            raw = raw[len(prefix):]
    raw = raw.strip().rstrip("g").strip()
    try:
        return float(raw)
    except ValueError:
        logger.debug("parse_weight_line: could not parse %r", raw)
        return None


# ─────────────────────────────────────────────
# WeightMonitor  (threaded serial reader)
# ─────────────────────────────────────────────

class WeightMonitor:
    """
    Background thread that:
      1. Reads weight lines from the ESP32 UART.
      2. Maintains a rolling buffer.
      3. Calls `on_delta(DeltaEvent)` whenever a significant, stable delta fires.

    Usage:
        monitor = WeightMonitor(on_delta=my_handler)
        monitor.start()
        ...
        monitor.stop()

    The `on_delta` callback runs on the monitor's background thread.
    Keep it fast (queue to another thread or use threading.Event if needed).
    """

    def __init__(
        self,
        on_delta: Callable[[DeltaEvent], None],
        port: str = SERIAL_PORT,
        baud_rate: int = BAUD_RATE,
    ) -> None:
        self._on_delta = on_delta
        self._port = port
        self._baud_rate = baud_rate

        self._buffer: deque[float] = deque(maxlen=BUFFER_SIZE)
        self._previous_stable: Optional[float] = None
        self._last_event_time: float = 0.0

        self._running = False
        self._thread: Optional[threading.Thread] = None

    # ── Lifecycle ─────────────────────────────

    def start(self) -> None:
        """Start the background reader thread."""
        if self._running:
            logger.warning("WeightMonitor already running")
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._read_loop, name="WeightMonitor", daemon=True
        )
        self._thread.start()
        logger.info("WeightMonitor started on %s @ %d baud", self._port, self._baud_rate)

    def stop(self, timeout: float = 3.0) -> None:
        """Signal the reader thread to stop and wait for it."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=timeout)
        logger.info("WeightMonitor stopped")

    def reset_baseline(self) -> None:
        """
        Clear buffer and previous stable weight.
        Call this at session start so the first stable reading becomes the baseline.
        """
        self._buffer.clear()
        self._previous_stable = None
        self._last_event_time = 0.0
        logger.info("WeightMonitor baseline reset")

    # ── Inject a reading manually (for testing without hardware) ──────

    def inject_reading(self, grams: float) -> None:
        """
        Push a synthetic weight reading into the monitor.
        Useful for unit tests and the demo mode in session_controller.py.
        """
        self._buffer.append(grams)
        self._evaluate_buffer()

    # ── Internal ──────────────────────────────

    def _read_loop(self) -> None:
        """Main thread loop: open serial port, read lines, feed buffer."""
        try:
            import serial  # type: ignore[import]
        except ImportError:
            logger.error(
                "pyserial not installed.  Run:  pip install pyserial"
            )
            self._running = False
            return

        ser = None
        while self._running:
            try:
                if ser is None or not ser.is_open:
                    ser = serial.Serial(self._port, self._baud_rate, timeout=1.0)
                    logger.info("Serial port %s opened", self._port)

                raw = ser.readline().decode("utf-8", errors="ignore")
                weight = parse_weight_line(raw)
                if weight is None:
                    continue

                self._buffer.append(weight)
                self._evaluate_buffer()

            except Exception as exc:  # noqa: BLE001
                logger.error("Serial read error: %s — retrying in 2s", exc)
                if ser:
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None
                time.sleep(2.0)

        if ser and ser.is_open:
            ser.close()

    def _evaluate_buffer(self) -> None:
        """
        Called after every new reading.
        Checks stability, computes delta, and fires DeltaEvent if warranted.
        """
        if len(self._buffer) < BUFFER_SIZE:
            return  # not enough data yet

        readings = list(self._buffer)
        current_stable = stable_weight_from_buffer(readings)

        if current_stable is None:
            return  # still oscillating — hand is probably still inside

        # First stable reading ever → just record baseline, no event
        if self._previous_stable is None:
            self._previous_stable = current_stable
            logger.info("Baseline weight established: %.1f g", current_stable)
            return

        delta = compute_delta(self._previous_stable, current_stable)

        # Ignore tiny fluctuations (thermal drift, vibration)
        if not is_significant(delta):
            return

        # Reject physically implausible jumps (corrupt UART frame or heavy shock)
        if not is_plausible(delta):
            logger.warning(
                "Delta %.1f g exceeds MAX_DELTA_G — discarding", delta
            )
            return

        # Cooldown: avoid double-firing for the same physical event
        now = time.monotonic()
        if now - self._last_event_time < COOLDOWN_SECS:
            logger.debug("Cooldown active — suppressing delta %.1f g", delta)
            return

        # 🎯 All checks passed → emit event
        event = DeltaEvent(
            previous_stable=self._previous_stable,
            current_stable=current_stable,
        )
        logger.info("DeltaEvent fired: %s", event)

        self._previous_stable = current_stable
        self._last_event_time = now
        self._buffer.clear()   # avoid re-triggering on the same window

        self._on_delta(event)


# ─────────────────────────────────────────────
# Self-test / demo (run without hardware)
# ─────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")

    events_received: list[DeltaEvent] = []

    def demo_handler(ev: DeltaEvent) -> None:
        events_received.append(ev)
        print(f"  → {ev}")

    monitor = WeightMonitor(on_delta=demo_handler)

    print("=== WeightMonitor inject demo ===\n")

    # Simulate: cabinet door opens, shelf weight ~1000g (10 stable readings)
    print("Feeding baseline (1000g)…")
    for _ in range(BUFFER_SIZE):
        monitor.inject_reading(1000.0)

    # Simulate: customer picks up OJ (–350g), hand oscillates then settles at 650g
    print("Simulating hand jitter then settling at 650g…")
    for v in [980, 850, 700, 660, 655, 652, 651, 650, 650, 650]:
        monitor.inject_reading(float(v))

    # Simulate: customer picks up sandwich (–200g), settles at 450g
    time.sleep(COOLDOWN_SECS + 0.1)   # pass cooldown in demo
    monitor._last_event_time = 0       # fast-forward cooldown for demo
    print("Simulating pick of Sandwich, settling at 450g…")
    for v in [640, 550, 470, 455, 451, 450, 450, 450, 450, 450]:
        monitor.inject_reading(float(v))

    # Simulate: put-back OJ (+350g)
    monitor._last_event_time = 0
    print("Simulating put-back OJ, settling at 800g…")
    for v in [460, 550, 700, 790, 798, 799, 800, 800, 800, 800]:
        monitor.inject_reading(float(v))

    print(f"\nTotal DeltaEvents received: {len(events_received)}")
    for i, ev in enumerate(events_received, 1):
        print(f"  {i}. {ev}")

    # Helper function unit tests
    print("\n=== Helper function tests ===")
    assert is_stable([1000]*10), "uniform readings should be stable"
    assert not is_stable([1000, 800]), "wide spread should not be stable"
    assert parse_weight_line("WEIGHT:752.3") == 752.3
    assert parse_weight_line("W: 200.0 g") == 200.0
    assert parse_weight_line("bad-data") is None
    assert is_significant(55.0) is True
    assert is_significant(10.0) is False
    print("  All assertions passed ✓")
