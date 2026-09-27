from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import serial


GATEWAY_DIR = Path(__file__).resolve().parents[1]
if str(GATEWAY_DIR) not in sys.path:
    sys.path.insert(0, str(GATEWAY_DIR))

from ai_weight_fusion import AiWeightFusion
from config import load_settings
from models import ProductCatalogItem
from product_catalog import ProductCatalog, load_default_catalog
from stable_weight import StableWeightEngine
from temp_cart import TempCart
from uart_parser import parse_uart_line
from vision_runner import AiObservationStore, VisionRunner


@dataclass
class ProductTestResult:
    sku: str
    name: str
    passed: bool = False
    pickup_delta_g: float | None = None
    put_back_delta_g: float | None = None
    failure_reason: str | None = None


def main() -> None:
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s | %(message)s",
    )
    settings = load_settings(str(GATEWAY_DIR / ".env"))
    if not settings.ai_fusion_enabled or not settings.ai_model_path:
        raise SystemExit("AI fusion is disabled or AI_MODEL_PATH is empty in .env")

    catalog = load_default_catalog()
    args = _parse_args(catalog)
    products = _selected_products(catalog, args)
    observations = AiObservationStore()
    fusion = AiWeightFusion(
        catalog=catalog,
        observations=observations,
        observation_ttl_seconds=settings.ai_observation_ttl_seconds,
        max_match_quantity=settings.max_match_quantity,
    )
    vision = VisionRunner(
        model_path=settings.ai_model_path,
        camera_device=settings.ai_camera_device,
        confidence_threshold=settings.ai_confidence_threshold,
        stable_frames=settings.ai_stable_frames,
        store=observations,
        preview_enabled=settings.ai_preview_enabled,
        preview_host=settings.ai_preview_host,
        preview_port=settings.ai_preview_port,
    )

    print("Stop python app.py before running this test.", flush=True)
    print("Keep only the product currently requested on the primary shelf.", flush=True)
    print(
        f"UART={settings.serial_port} camera={settings.ai_camera_device} "
        f"stable_samples={settings.stable_window_size} "
        f"resample={settings.weight_stability_resample_seconds}s",
        flush=True,
    )
    print(
        "TEST_PLAN | "
        + " -> ".join(f"{product.name} ({product.ai_class})" for product in products),
        flush=True,
    )

    results: list[ProductTestResult] = []
    vision.start()
    try:
        with serial.Serial(
            settings.serial_port,
            settings.baud_rate,
            timeout=settings.serial_timeout_seconds,
        ) as uart:
            for index, product in enumerate(products, start=1):
                result = _test_product(
                    uart=uart,
                    settings=settings,
                    catalog=catalog,
                    observations=observations,
                    fusion=fusion,
                    product=product,
                    index=index,
                    total=len(products),
                    phase_timeout_seconds=args.phase_timeout,
                )
                results.append(result)
    except KeyboardInterrupt:
        print("Test stopped by user.", flush=True)
        return
    finally:
        vision.stop()

    _print_summary(results)
    failed = [result.sku for result in results if not result.passed]
    if failed:
        raise SystemExit(f"ALL_PRODUCTS_TEST_FAILED | failed={','.join(failed)}")
    print("ALL_PRODUCTS_TEST_PASSED", flush=True)


def _parse_args(catalog: ProductCatalog) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Live AI + loadcell pickup/put-back test for one or all catalog products."
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--all",
        action="store_true",
        help="Test every product in product_catalog.py in catalog order.",
    )
    selection.add_argument(
        "--sku",
        action="append",
        choices=[product.sku for product in catalog.all_products()],
        help="Test one SKU. Repeat this option to test a selected subset.",
    )
    parser.add_argument(
        "--phase-timeout",
        type=float,
        default=90.0,
        help="Maximum seconds to wait for each pickup or put-back phase (default: 90).",
    )
    return parser.parse_args()


def _selected_products(
    catalog: ProductCatalog,
    args: argparse.Namespace,
) -> list[ProductCatalogItem]:
    if args.all:
        return catalog.all_products()
    selected_skus = args.sku or ["milo"]
    return [
        product
        for sku in selected_skus
        if (product := catalog.get_by_sku(sku)) is not None
    ]


def _test_product(
    *,
    uart,
    settings,
    catalog: ProductCatalog,
    observations: AiObservationStore,
    fusion: AiWeightFusion,
    product: ProductCatalogItem,
    index: int,
    total: int,
    phase_timeout_seconds: float,
) -> ProductTestResult:
    result = ProductTestResult(sku=product.sku, name=product.name)
    cart = TempCart()
    engine = StableWeightEngine(settings, catalog)

    print("", flush=True)
    print(
        f"PRODUCT_START | {index}/{total} | sku={product.sku} | "
        f"name={product.name} | ai_label={product.ai_class} | "
        f"catalog_weight={product.unit_weight_grams:.1f}g | "
        f"tolerance=±{product.tolerance_grams:.1f}g",
        flush=True,
    )
    input(
        f"Place only {product.name} on shelf {settings.primary_shelf_id}, "
        "show it to the camera, then press Enter: "
    )

    # Clear after the operator swaps products. Otherwise frames collected while
    # the prompt is waiting can let the previous product win the AI vote.
    observations.clear()
    uart.reset_input_buffer()
    uart.write(b"STATUS\n")
    uart.flush()

    current_weight: float | None = None
    last_sample_at = 0.0
    phase = "baseline"
    phase_started_at = time.monotonic()
    ai_wait_announced = False

    while True:
        current_weight = _read_weight(
            uart=uart,
            settings=settings,
            current_weight=current_weight,
        )
        now = time.monotonic()
        if current_weight is None:
            if now - phase_started_at > phase_timeout_seconds:
                return _fail(result, "uart_weight_timeout")
            continue
        if now - last_sample_at < settings.weight_stability_resample_seconds:
            continue
        last_sample_at = now

        detection = engine.process_weight(current_weight, cart)
        stable_weight = engine.current_stable_weight_g
        if phase == "baseline" and now - phase_started_at > phase_timeout_seconds:
            return _fail(result, "baseline_or_expected_ai_label_timeout")

        if phase == "baseline" and engine.is_weight_stable and stable_weight is not None:
            expected_ai_seen = any(
                observation.label == product.ai_class
                for observation in observations.recent(
                    settings.ai_observation_ttl_seconds
                )
            )
            if not expected_ai_seen:
                if not ai_wait_announced:
                    print(
                        f"WAITING_FOR_AI | expected_label={product.ai_class} | "
                        f"keep {product.name} fully visible to the camera",
                        flush=True,
                    )
                    ai_wait_announced = True
                continue

            offset = stable_weight - product.unit_weight_grams
            print(
                f"BASELINE_READY | sku={product.sku} | measured={stable_weight:.2f}g | "
                f"catalog={product.unit_weight_grams:.2f}g | offset={offset:+.2f}g",
                flush=True,
            )
            if abs(offset) > product.tolerance_grams:
                print(
                    f"BASELINE_WARNING | sku={product.sku} | measured weight is outside "
                    "the configured tolerance; pickup is expected to fail until catalog/calibration is corrected",
                    flush=True,
                )
            print(
                f"ACTION_PICKUP | Lift {product.name} completely, keep it visible to the camera, "
                "and do not touch the shelf until a result appears.",
                flush=True,
            )
            phase = "pickup"
            phase_started_at = now

        if phase in {"pickup", "put_back"} and now - phase_started_at > phase_timeout_seconds:
            return _fail(result, f"{phase}_timeout")

        if detection is None:
            continue

        print(f"WEIGHT_DETECTION | {detection.to_dict()}", flush=True)
        fused = fusion.fuse(detection, cart)
        print(f"FUSED_DETECTION | {fused.to_dict()}", flush=True)

        if phase == "pickup":
            if fused.direction != "pickup":
                continue
            result.pickup_delta_g = fused.delta_g
            if fused.confidence == "uncertain" or not fused.sku:
                _print_failed_action(product, fused.reason)
                return _fail(result, f"pickup:{fused.reason}")
            if fused.sku != product.sku:
                reason = f"expected_{product.sku}_but_detected_{fused.sku}"
                _print_failed_action(product, reason)
                return _fail(result, f"pickup:{reason}")

            cart.add_item(product, fused.quantity)
            print(
                f"PASS_PICKUP | sku={product.sku} | delta={fused.delta_g:.2f}g | "
                f"residual={fused.residual_g:.2f}g | cart_items={cart.total_quantity}",
                flush=True,
            )
            print(
                f"ACTION_PUT_BACK | Show {product.name} to the camera, put it back, "
                "then do not touch the shelf until a result appears.",
                flush=True,
            )
            phase = "put_back"
            phase_started_at = now
            continue

        if phase == "put_back":
            if fused.direction != "put_back":
                continue
            result.put_back_delta_g = fused.delta_g
            if fused.confidence == "uncertain" or fused.sku != product.sku:
                reason = fused.reason if fused.sku is None else f"detected_{fused.sku}"
                return _fail(result, f"put_back:{reason}")

            removed = cart.remove_item(product.sku, fused.quantity)
            if not removed or not cart.is_empty():
                return _fail(result, "put_back:cart_not_empty")

            result.passed = True
            print(
                f"PASS_PUT_BACK | sku={product.sku} | delta={fused.delta_g:.2f}g | "
                f"residual={fused.residual_g:.2f}g | cart_items=0",
                flush=True,
            )
            print(f"PRODUCT_TEST_PASSED | sku={product.sku}", flush=True)
            return result


def _read_weight(*, uart, settings, current_weight: float | None) -> float | None:
    raw = uart.readline()
    if not raw:
        return current_weight

    line = raw.decode("utf-8", errors="replace").strip()
    if not line:
        return current_weight
    message = parse_uart_line(line)
    print(f"UART | {line}", flush=True)
    if message is None:
        return current_weight

    if message.kind == "weight":
        shelf_id = int(message.payload.get("shelf_id", settings.primary_shelf_id))
        if shelf_id == settings.primary_shelf_id:
            return message.value
    elif message.kind == "status" and "weight" in message.payload:
        try:
            return float(message.payload["weight"])
        except ValueError:
            return current_weight
    return current_weight


def _print_failed_action(product: ProductCatalogItem, reason: str) -> None:
    print(
        f"ACTION_RECOVER | sku={product.sku} | reason={reason} | "
        "put the product back before continuing or rerunning this SKU",
        flush=True,
    )


def _fail(result: ProductTestResult, reason: str) -> ProductTestResult:
    result.failure_reason = reason
    print(f"PRODUCT_TEST_FAILED | sku={result.sku} | reason={reason}", flush=True)
    return result


def _print_summary(results: list[ProductTestResult]) -> None:
    print("", flush=True)
    print("ALL_PRODUCTS_SUMMARY", flush=True)
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        pickup = "-" if result.pickup_delta_g is None else f"{result.pickup_delta_g:.2f}g"
        put_back = "-" if result.put_back_delta_g is None else f"{result.put_back_delta_g:.2f}g"
        reason = result.failure_reason or "ok"
        print(
            f"RESULT | {status} | sku={result.sku} | pickup={pickup} | "
            f"put_back={put_back} | reason={reason}",
            flush=True,
        )


if __name__ == "__main__":
    main()
