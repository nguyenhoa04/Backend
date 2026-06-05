from __future__ import annotations

import os
import re

import serial


SERIAL_PORT = "/dev/ttyUSB0"
BAUD_RATE = 115200
BASE_WEIGHT = 750.0

PRODUCT_NAME = "Orange Juice 330ml"
UNIT_PRICE_LABEL = "15,000 VND"

WEIGHT_RE = re.compile(r"WEIGHT:\s*(-?\d+(?:\.\d+)?)\s*g?", re.IGNORECASE)


def parse_weight(line: str) -> float | None:
    match = WEIGHT_RE.search(line)
    if not match:
        return None
    return float(match.group(1))


def render_cart(current_weight: float) -> None:
    s = BASE_WEIGHT - current_weight
    os.system("clear")
    print(f"Current weight: {current_weight:.1f}g | Base: {BASE_WEIGHT:.0f}g | S: {s:.1f}g")

    if s > 0:
        print("[GIO HANG]")
        print(f"San pham : {PRODUCT_NAME}")
        print(f"Can nang : {s:.1f}g")
        print(f"Don gia  : {UNIT_PRICE_LABEL}")
        print("----------------------")
    else:
        print("[GIO HANG TRONG] - san pham da dat lai")


def main() -> None:
    print(f"Reading UART from {SERIAL_PORT} @ {BAUD_RATE}. Press Ctrl+C to exit.")
    with serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1) as ser:
        while True:
            raw = ser.readline()
            if not raw:
                continue

            line = raw.decode("utf-8", errors="ignore").strip()
            current_weight = parse_weight(line)
            if current_weight is None:
                continue

            render_cart(current_weight)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
