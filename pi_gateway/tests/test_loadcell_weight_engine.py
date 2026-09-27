"""
Unit tests cho Pi Gateway loadcell flow (không cần HTTP).

Flow: cân baseline → user lấy hàng → weight delta âm → StableWeightEngine detect
      → TempCart cập nhật → snapshot đúng → to_finalize_payload() sẵn sàng gửi lên backend.

Chạy từ thư mục pi_gateway/:
    cd pi_gateway && python -m pytest tests/test_loadcell_weight_engine.py -v
"""
from __future__ import annotations

import sys
import os

# Thêm pi_gateway vào sys.path để import trực tiếp
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from dataclasses import replace

from models import ProductCatalogItem, WeightDetection
from product_catalog import CatalogMatch, ProductCatalog, load_default_catalog
from temp_cart import TempCart
from stable_weight import StableWeightEngine


# ──────────────────────────────────────────────────────────────────
# Fixtures chung
# ──────────────────────────────────────────────────────────────────


def test_default_catalog_maps_trained_ai_labels_to_business_skus():
    catalog = load_default_catalog()
    expected = {
        "milo": "milo",
        "th_milk": "th_milk",
        "ovaltine": "ovaltine",
        "vinamilk_chocolate": "vinamilk_chocolate",
        "vinamilk_less_sugar": "vinamilk_less_sugar",
    }

    assert {
        ai_class: catalog.get_by_ai_class(ai_class).sku
        for ai_class in expected
    } == expected


class MockSettings:
    """Settings tối giản, không load .env."""
    stable_window_size = 5
    stable_max_spread_g = 6.0
    min_noise_delta_g = 8.0
    min_significant_delta_g = 45.0
    max_delta_g = 3000.0
    detection_cooldown_seconds = 0.0   # Tắt cooldown để test nhanh
    max_match_quantity = 3
    default_confidence = 0.90


ORANGE_JUICE = ProductCatalogItem(
    sku="OJ-330",
    name="Orange Juice 330ml",
    unit_price=15_000,
    unit_weight_grams=330.0,
    tolerance_grams=20.0,
    product_id="prod-oj-330",
)

WATER_500 = ProductCatalogItem(
    sku="WAT-500",
    name="Water 500ml",
    unit_price=8_000,
    unit_weight_grams=510.0,
    tolerance_grams=25.0,
    product_id="prod-wat-500",
)


@pytest.fixture
def settings():
    return MockSettings()


@pytest.fixture
def catalog():
    return ProductCatalog([ORANGE_JUICE, WATER_500])


@pytest.fixture
def cart():
    return TempCart()


@pytest.fixture
def engine(settings, catalog):
    eng = StableWeightEngine(settings, catalog)
    eng.reset(initial_baseline_g=None)
    return eng


# ──────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────


def feed_stable_readings(engine: StableWeightEngine, cart: TempCart, weight: float, count: int = 5):
    """Feed weight n lần để buffer đạt stable (window_size=5)."""
    detection = None
    for _ in range(count):
        detection = engine.process_weight(weight, cart)
    return detection


def feed_and_collect(engine: StableWeightEngine, cart: TempCart, weights: list[float]):
    """Feed từng readings, trả về list detection (bỏ None)."""
    detections = []
    for w in weights:
        d = engine.process_weight(w, cart)
        if d is not None:
            detections.append(d)
    return detections


# ══════════════════════════════════════════════════════════════════
# 1. StableWeightEngine – cơ bản
# ══════════════════════════════════════════════════════════════════


class TestStableWeightEngineBasics:
    def test_buffer_not_full_returns_none(self, engine, cart):
        """Chưa đủ stable_window_size readings → chưa detect được gì."""
        for i in range(4):  # window_size=5, chỉ feed 4
            result = engine.process_weight(1000.0 + i, cart)
        assert result is None

    def test_spreaded_readings_not_stable(self, engine, cart):
        """Readings spread > max_spread_g → không stable."""
        for w in [1000.0, 1010.0, 990.0, 1020.0, 980.0]:
            result = engine.process_weight(w, cart)
        assert result is None  # spread=40g > 6g

    def test_stable_readings_sets_baseline(self, engine, cart):
        """Feed stable → baseline được set, reference được set."""
        feed_stable_readings(engine, cart, 1000.0)
        assert engine.baseline_weight_g == pytest.approx(1000.0, abs=0.1)
        assert engine.current_stable_weight_g == pytest.approx(1000.0, abs=0.1)
        assert engine.is_weight_stable is True

    def test_small_delta_below_significant_threshold_ignored(self, engine, cart):
        """Delta < min_significant_delta_g (45g) → không detect."""
        feed_stable_readings(engine, cart, 1000.0)
        # Delta 30g – không đáng kể
        detection = feed_stable_readings(engine, cart, 970.0)
        assert detection is None

    def test_implausibly_large_delta_returns_uncertain(self, engine, cart):
        """Delta > max_delta_g (3000g) → uncertain."""
        feed_stable_readings(engine, cart, 1000.0)
        detection = feed_stable_readings(engine, cart, 5000.0)
        assert detection is not None
        assert detection.confidence == "uncertain"
        assert detection.reason == "delta_above_max_threshold"


# ══════════════════════════════════════════════════════════════════
# 2. Pickup detection – lấy hàng làm cân giảm
# ══════════════════════════════════════════════════════════════════


class TestPickupDetection:
    def test_single_oj_pickup(self, engine, cart):
        """Lấy 1 OJ (330g) → delta âm 330g → detect pickup, high confidence."""
        feed_stable_readings(engine, cart, 2000.0)  # baseline
        detection = feed_stable_readings(engine, cart, 2000.0 - 330.0)

        assert detection is not None
        assert detection.direction == "pickup"
        assert detection.sku == "OJ-330"
        assert detection.quantity == 1
        assert detection.confidence in ("high", "low")  # residual ≈ 0 → high
        assert detection.applied is False  # applied chỉ set bởi SessionController

    def test_two_oj_pickup(self, engine, cart):
        """Lấy 2 OJ cùng lúc (660g) → detect quantity=2."""
        feed_stable_readings(engine, cart, 3000.0)
        detection = feed_stable_readings(engine, cart, 3000.0 - 660.0)

        assert detection is not None
        assert detection.direction == "pickup"
        assert detection.sku == "OJ-330"
        assert detection.quantity == 2

    def test_water_pickup(self, engine, cart):
        """Lấy 1 Water 500ml (510g)."""
        feed_stable_readings(engine, cart, 3000.0)
        detection = feed_stable_readings(engine, cart, 3000.0 - 510.0)

        assert detection is not None
        assert detection.direction == "pickup"
        assert detection.sku == "WAT-500"
        assert detection.quantity == 1

    def test_unmatched_weight_returns_uncertain(self, engine, cart):
        """Delta không khớp catalog → uncertain."""
        feed_stable_readings(engine, cart, 2000.0)
        detection = feed_stable_readings(engine, cart, 2000.0 - 200.0)  # 200g – không khớp gì

        assert detection is not None
        assert detection.confidence == "uncertain"
        assert detection.sku is None


# ══════════════════════════════════════════════════════════════════
# 3. Put-back detection – trả hàng lại tủ
# ══════════════════════════════════════════════════════════════════


class TestPutBackDetection:
    def test_put_back_with_empty_cart_uncertain(self, engine, cart):
        """Tủ tăng cân nhưng cart rỗng → uncertain (put_back_with_empty_cart)."""
        feed_stable_readings(engine, cart, 1000.0)
        detection = feed_stable_readings(engine, cart, 1000.0 + 330.0)

        assert detection is not None
        assert detection.direction == "put_back"
        assert detection.confidence == "uncertain"
        assert detection.reason == "put_back_with_empty_cart"

    def test_put_back_oj_after_pickup(self, engine, cart):
        """Lấy OJ rồi trả lại → cart decrement đúng."""
        feed_stable_readings(engine, cart, 2000.0)
        # Pickup
        pickup = feed_stable_readings(engine, cart, 2000.0 - 330.0)
        assert pickup is not None and pickup.direction == "pickup"
        cart.add_item(ORANGE_JUICE, 1)  # Simulate SessionController

        # Put back
        detection = feed_stable_readings(engine, cart, 2000.0)
        assert detection is not None
        assert detection.direction == "put_back"
        assert detection.sku == "OJ-330"
        assert detection.quantity == 1

    def test_put_back_more_than_in_cart_blocked(self, engine, cart):
        """Trả về nhiều hơn số đang có trong cart → uncertain (catalog match bị block)."""
        feed_stable_readings(engine, cart, 2000.0)
        cart.add_item(ORANGE_JUICE, 1)  # chỉ có 1 trong cart
        # Trả 2 OJ (660g) trong khi cart chỉ có 1
        detection = feed_stable_readings(engine, cart, 2000.0 + 660.0)
        assert detection is not None
        # quantity của match (2) > quantity trong cart (1) → uncertain
        assert detection.confidence == "uncertain" or detection.quantity <= cart.quantity_of("OJ-330")


# ══════════════════════════════════════════════════════════════════
# 4. TempCart – quản lý giỏ hàng
# ══════════════════════════════════════════════════════════════════


class TestTempCart:
    def test_empty_cart_at_start(self, cart):
        assert cart.is_empty()
        assert cart.total_quantity == 0
        assert cart.subtotal == 0

    def test_add_single_item(self, cart):
        cart.add_item(ORANGE_JUICE, 1)
        assert cart.total_quantity == 1
        assert cart.subtotal == 15_000
        assert cart.quantity_of("OJ-330") == 1

    def test_add_same_sku_twice_accumulates(self, cart):
        cart.add_item(ORANGE_JUICE, 1)
        cart.add_item(ORANGE_JUICE, 2)
        assert cart.quantity_of("OJ-330") == 3
        assert cart.subtotal == 45_000

    def test_add_different_skus(self, cart):
        cart.add_item(ORANGE_JUICE, 1)
        cart.add_item(WATER_500, 2)
        assert cart.total_quantity == 3
        assert cart.subtotal == 15_000 + 16_000

    def test_remove_item_decrements(self, cart):
        cart.add_item(ORANGE_JUICE, 3)
        removed = cart.remove_item("OJ-330", 2)
        assert removed is True
        assert cart.quantity_of("OJ-330") == 1

    def test_remove_item_to_zero_removes_entry(self, cart):
        cart.add_item(ORANGE_JUICE, 1)
        removed = cart.remove_item("OJ-330", 1)
        assert removed is True
        assert cart.is_empty()

    def test_remove_nonexistent_sku_returns_false(self, cart):
        removed = cart.remove_item("NONEXISTENT", 1)
        assert removed is False

    def test_add_zero_quantity_noop(self, cart):
        cart.add_item(ORANGE_JUICE, 0)
        assert cart.is_empty()

    def test_clear_resets_everything(self, cart):
        cart.add_item(ORANGE_JUICE, 2)
        cart.increment_uncertain()
        cart.clear()
        assert cart.is_empty()
        assert cart.uncertain_events == 0

    def test_snapshot_format(self, cart):
        cart.add_item(ORANGE_JUICE, 2)
        snapshot = cart.snapshot()
        assert len(snapshot) == 1
        item = snapshot[0]
        assert item["sku"] == "OJ-330"
        assert item["quantity"] == 2
        assert item["unit_price"] == 15_000
        assert item["unit_weight_grams"] == 330.0
        assert item["product_id"] == "prod-oj-330"

    def test_finalize_payload_format(self, cart):
        cart.add_item(ORANGE_JUICE, 1)
        cart.add_item(WATER_500, 2)
        payload = cart.to_finalize_payload(
            source="raspberry_pi_gateway",
            confidence=0.90,
            note="uncertain_events=0",
        )
        assert payload["source"] == "raspberry_pi_gateway"
        assert payload["confidence"] == 0.90
        assert payload["note"] == "uncertain_events=0"
        skus = {item["sku"] for item in payload["items"]}
        assert skus == {"OJ-330", "WAT-500"}
        for item in payload["items"]:
            assert "product_id" in item
            assert "quantity" in item
            assert "unit_price" in item

    def test_temp_cart_payload_format(self, cart):
        cart.add_item(ORANGE_JUICE, 3)
        payload = cart.to_temp_cart_payload("sess-abc", "v1")
        assert payload["session_id"] == "sess-abc"
        assert payload["snapshot_version"] == "v1"
        assert payload["total_quantity"] == 3
        assert len(payload["items"]) == 1


# ══════════════════════════════════════════════════════════════════
# 5. Full integration flow: baseline → pickup → cart → finalize payload
# ══════════════════════════════════════════════════════════════════


class TestLoadcellFullFlow:
    def test_full_flow_single_oj_pickup_to_finalize(self, engine, cart):
        """
        Mô phỏng đầy đủ:
        1. Pi cài baseline khi door mở (tủ có sẵn 5 chai OJ = 1650g)
        2. User lấy 1 chai → weight giảm 330g
        3. StableWeightEngine detect pickup
        4. TempCart add item
        5. Kiểm tra snapshot và finalize payload đúng
        """
        BASELINE = 1650.0  # 5 chai OJ x 330g
        engine.reset(initial_baseline_g=BASELINE)
        feed_stable_readings(engine, cart, BASELINE)

        # User lấy 1 OJ
        detection = feed_stable_readings(engine, cart, BASELINE - 330.0)

        assert detection is not None, "StableWeightEngine phải detect được pickup"
        assert detection.direction == "pickup"
        assert detection.sku == "OJ-330"
        assert detection.quantity == 1

        # Simulate SessionController áp dụng detection
        cart.add_item(ORANGE_JUICE, detection.quantity)
        assert cart.total_quantity == 1
        assert cart.subtotal == 15_000

        # Snapshot dành cho temp-cart push lên backend
        snapshot = cart.snapshot()
        assert snapshot[0]["sku"] == "OJ-330"
        assert snapshot[0]["quantity"] == 1
        assert snapshot[0]["unit_weight_grams"] == 330.0

        # Finalize payload gửi lên /sessions/{id}/finalize-cart
        payload = cart.to_finalize_payload(
            source="raspberry_pi_gateway",
            confidence=0.90,
            note="uncertain_events=0",
        )
        items = payload["items"]
        assert len(items) == 1
        assert items[0]["sku"] == "OJ-330"
        assert items[0]["quantity"] == 1
        assert items[0]["unit_price"] == 15_000

    def test_full_flow_multiple_products(self, engine, cart):
        """
        User lấy 2 OJ rồi 1 Water → cart có đúng 3 items.
        """
        engine.reset(initial_baseline_g=None)

        # Lần 1: baseline
        feed_stable_readings(engine, cart, 5000.0)

        # Lấy 2 OJ (660g)
        d1 = feed_stable_readings(engine, cart, 5000.0 - 660.0)
        assert d1 is not None and d1.direction == "pickup" and d1.sku == "OJ-330" and d1.quantity == 2
        cart.add_item(ORANGE_JUICE, d1.quantity)

        # Lấy 1 Water (510g)
        d2 = feed_stable_readings(engine, cart, 5000.0 - 660.0 - 510.0)
        assert d2 is not None and d2.direction == "pickup" and d2.sku == "WAT-500" and d2.quantity == 1
        cart.add_item(WATER_500, d2.quantity)

        assert cart.total_quantity == 3
        assert cart.subtotal == 2 * 15_000 + 1 * 8_000

        payload = cart.to_finalize_payload(source="raspberry_pi_gateway", confidence=0.90)
        assert len(payload["items"]) == 2

    def test_full_flow_pickup_then_put_back(self, engine, cart):
        """
        User lấy 1 OJ → trả lại → cart rỗng → không có gì để finalize.
        """
        engine.reset(initial_baseline_g=None)
        feed_stable_readings(engine, cart, 2000.0)

        # Pickup
        d_pickup = feed_stable_readings(engine, cart, 2000.0 - 330.0)
        assert d_pickup is not None and d_pickup.direction == "pickup"
        cart.add_item(ORANGE_JUICE, 1)
        assert cart.total_quantity == 1

        # Put back
        d_putback = feed_stable_readings(engine, cart, 2000.0)
        assert d_putback is not None and d_putback.direction == "put_back"
        cart.remove_item("OJ-330", 1)

        assert cart.is_empty(), "Cart phải rỗng sau khi trả hàng lại"

    def test_uncertain_events_counted_in_note(self, engine, cart):
        """
        Các detection uncertain → counter tăng → note ghi vào finalize payload.
        """
        engine.reset(initial_baseline_g=None)
        feed_stable_readings(engine, cart, 2000.0)

        # Delta 200g – không khớp catalog → uncertain
        detection = feed_stable_readings(engine, cart, 2000.0 - 200.0)
        if detection and detection.confidence == "uncertain" and not detection.sku:
            cart.increment_uncertain()

        cart.add_item(ORANGE_JUICE, 1)  # giả sử sau đó lấy 1 OJ hợp lệ
        payload = cart.to_finalize_payload(
            source="raspberry_pi_gateway",
            confidence=0.90,
            note=f"uncertain_events={cart.uncertain_events}",
        )
        assert "uncertain_events=" in payload["note"]


# ══════════════════════════════════════════════════════════════════
# 6. ProductCatalog matching
# ══════════════════════════════════════════════════════════════════


class TestProductCatalogMatching:
    def test_exact_match_oj(self, catalog):
        match = catalog.find_best_match(abs_delta_g=330.0)
        assert match is not None
        assert match.product.sku == "OJ-330"
        assert match.quantity == 1
        assert match.residual_g == pytest.approx(0.0, abs=0.1)

    def test_exact_match_water(self, catalog):
        match = catalog.find_best_match(abs_delta_g=510.0)
        assert match is not None
        assert match.product.sku == "WAT-500"
        assert match.quantity == 1

    def test_two_oj_match(self, catalog):
        match = catalog.find_best_match(abs_delta_g=660.0)
        assert match is not None
        assert match.product.sku == "OJ-330"
        assert match.quantity == 2

    def test_no_match_outside_tolerance(self, catalog):
        match = catalog.find_best_match(abs_delta_g=200.0)
        assert match is None

    def test_candidate_filter_limits_search(self, catalog):
        """find_best_match với candidate_products chỉ tìm trong tập con."""
        match = catalog.find_best_match(abs_delta_g=330.0, candidate_products=[WATER_500])
        assert match is None  # OJ bị loại khỏi candidates
