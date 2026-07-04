from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone

import httpx
import serial
from dotenv import load_dotenv


EMPTY_WEIGHT_THRESHOLD = 10.0
PRODUCT_WEIGHT_MIN = 60.0
PRODUCT_WEIGHT_MAX = 90.0
SERIAL_PORT = "/dev/ttyUSB0"
BAUD_RATE = 115200

PRODUCT_NAME = "Orange Juice 330ml"
UNIT_PRICE_LABEL = "15,000 VND"
UNIT_PRICE = 15000
SKU = "OJ-330"

WEIGHT_RE = re.compile(r"WEIGHT:\s*(-?\d+(?:\.\d+)?)\s*g?", re.IGNORECASE)


def parse_weight(line: str) -> float | None:
    match = WEIGHT_RE.search(line)
    if not match:
        return None
    return float(match.group(1))


def is_product_weight(weight: float) -> bool:
    normalized = abs(weight)
    return PRODUCT_WEIGHT_MIN <= normalized <= PRODUCT_WEIGHT_MAX


def is_empty_weight(weight: float) -> bool:
    return abs(weight) <= EMPTY_WEIGHT_THRESHOLD


def render_cart(
    current_weight: float,
    cart_weight: float | None,
    last_product_weight: float | None,
    app_sync_enabled: bool,
) -> None:
    os.system("clear")
    print(
        f"Current weight: {current_weight:.1f}g | "
        f"Product: {PRODUCT_WEIGHT_MIN:.0f}-{PRODUCT_WEIGHT_MAX:.0f}g | "
        f"Empty <= {EMPTY_WEIGHT_THRESHOLD:.0f}g"
    )
    if last_product_weight is not None:
        print(f"Last measured product weight: {last_product_weight:.1f}g")
    print(f"App sync: {'enabled' if app_sync_enabled else 'disabled'}")

    if cart_weight is not None:
        print("[GIO HANG]")
        print(f"San pham : {PRODUCT_NAME}")
        print(f"Can nang : {cart_weight:.1f}g")
        print(f"Don gia  : {UNIT_PRICE_LABEL}")
        print("----------------------")
    else:
        print("[GIO HANG TRONG] - san pham da dat lai")


class AppCartPusher:
    def __init__(self) -> None:
        load_dotenv()
        self.backend_base_url = os.getenv("BACKEND_BASE_URL", "").rstrip("/")
        self.device_code = os.getenv("DEVICE_CODE", "")
        self.device_key = os.getenv("DEVICE_KEY", "")
        self.session_id = os.getenv("TEST_SESSION_ID", "")
        self._last_payload_key: str | None = None
        self._last_push_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.backend_base_url and self.device_code and self.device_key and self.session_id)

    def push(self, current_weight: float, cart_weight: float | None) -> None:
        if not self.enabled:
            return

        if cart_weight is not None:
            items = [
                {
                    "sku": SKU,
                    "name": PRODUCT_NAME,
                    "quantity": 1,
                    "unit_price": UNIT_PRICE,
                    "unit_weight_grams": round(cart_weight, 1),
                }
            ]
            total_quantity = 1
        else:
            items = []
            total_quantity = 0

        payload_key = f"{total_quantity}:{round(cart_weight or 0, 1)}:{round(current_weight, 1)}"
        now = time.monotonic()
        if payload_key == self._last_payload_key and now - self._last_push_at < 1.0:
            return

        payload = {
            "session_id": self.session_id,
            "snapshot_version": f"raw-loadcell-{int(time.time() * 1000)}",
            "items": items,
            "total_quantity": total_quantity,
        }

        try:
            response = httpx.post(
                f"{self.backend_base_url}/api/v1/device-telemetry/temp-cart",
                json=payload,
                headers={
                    "X-Device-Code": self.device_code,
                    "X-Device-Key": self.device_key,
                    "X-Correlation-ID": f"test-cart-live:{int(time.time() * 1000)}",
                },
                timeout=3.0,
            )
            response.raise_for_status()
            self._last_payload_key = payload_key
            self._last_push_at = now
            print(f"App sync: OK | {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
        except httpx.HTTPError as exc:
            print(f"App sync: failed | {exc}")


def main() -> None:
    print(f"Reading UART from {SERIAL_PORT} @ {BAUD_RATE}. Press Ctrl+C to exit.")
    pusher = AppCartPusher()
    if pusher.enabled:
        print("App sync enabled.")
    else:
        print("App sync disabled. Set BACKEND_BASE_URL, DEVICE_CODE, DEVICE_KEY, TEST_SESSION_ID.")

    with serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1) as ser:
        cart_weight: float | None = None
        last_product_weight: float | None = None
        seen_product_on_scale = False
        item_in_cart = False
        while True:
            raw = ser.readline()
            if not raw:
                continue

            line = raw.decode("utf-8", errors="ignore").strip()
            current_weight = parse_weight(line)
            if current_weight is None:
                continue

            if is_product_weight(current_weight):
                seen_product_on_scale = True
                last_product_weight = current_weight
                if item_in_cart:
                    item_in_cart = False
                cart_weight = None
            elif (
                is_empty_weight(current_weight)
                and seen_product_on_scale
                and last_product_weight is not None
            ):
                item_in_cart = True
                cart_weight = last_product_weight

            render_cart(current_weight, cart_weight, last_product_weight, pusher.enabled)
            pusher.push(current_weight, cart_weight)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
