from __future__ import annotations

import argparse
import sys
from pathlib import Path


PI_GATEWAY_DIR = Path(__file__).resolve().parents[1]
if str(PI_GATEWAY_DIR) not in sys.path:
    sys.path.insert(0, str(PI_GATEWAY_DIR))

from config import load_settings
from esp32_bridge import Esp32Bridge
from uart_parser import parse_uart_line


def read_weight_samples(bridge: Esp32Bridge, sample_count: int) -> list[float]:
    samples: list[float] = []
    while len(samples) < sample_count:
        line = bridge.read_line()
        if line is None:
            continue

        message = parse_uart_line(line)
        if message and message.kind == "weight" and message.value is not None:
            samples.append(message.value)
            print(f"Sample {len(samples)}/{sample_count}: {message.value:.1f}g")

    return samples


def main() -> None:
    parser = argparse.ArgumentParser(description="Calibrate shelf tare weight from ESP32 weight readings.")
    parser.add_argument("--shelf-id", default="shelf_01")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--env", default=None, help="Optional path to pi_gateway .env file.")
    args = parser.parse_args()

    if args.samples <= 0:
        raise SystemExit("--samples must be greater than 0")

    settings = load_settings(args.env)
    bridge = Esp32Bridge(
        port=settings.serial_port,
        baud_rate=settings.baud_rate,
        timeout_seconds=settings.serial_timeout_seconds,
        reconnect_delay_seconds=settings.serial_reconnect_delay_seconds,
    )

    try:
        samples = read_weight_samples(bridge, args.samples)
    finally:
        bridge.close()

    tare_weight = sum(samples) / len(samples)
    print(f"Tare weight {args.shelf_id}: {tare_weight:.1f}g")


if __name__ == "__main__":
    main()
