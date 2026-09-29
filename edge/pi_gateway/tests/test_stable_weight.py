from gateway.stable_weight import StableWeightEngine
from gateway.temp_cart import TempCart

from tests.conftest import make_settings


def feed(engine, cart, weight, times=3):
    detection = None
    for _ in range(times):
        detection = engine.process_weight(weight, cart) or detection
    return detection


def test_unstable_readings_do_not_produce_a_weight(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    for weight in (1000.0, 1010.0, 1020.0):
        assert engine.process_weight(weight, cart) is None
    assert engine.is_weight_stable is False
    assert engine.current_stable_weight_g is None


def test_first_stable_weight_sets_baseline_without_detection(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    assert feed(engine, TempCart(), 1000.0) is None
    assert engine.is_weight_stable is True
    assert engine.baseline_weight_g == 1000.0
    assert engine.current_stable_weight_g == 1000.0


def test_pickup_is_matched_against_catalog(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    feed(engine, cart, 1000.0)
    detection = feed(engine, cart, 650.0)

    assert detection.direction == "pickup"
    assert detection.sku == "OJ-330"
    assert detection.quantity == 1
    assert detection.confidence == "high"
    assert detection.delta_g == -350.0


def test_small_delta_is_ignored(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    feed(engine, cart, 1000.0)
    assert feed(engine, cart, 990.0) is None


def test_implausible_delta_is_uncertain_and_resets_reference(catalog):
    engine = StableWeightEngine(make_settings(max_delta_g=500.0), catalog)
    cart = TempCart()
    feed(engine, cart, 1000.0)
    detection = feed(engine, cart, 2000.0)
    assert detection.confidence == "uncertain"
    assert detection.reason == "delta_above_max_threshold"
    # The new weight is now the reference, so repeating it detects nothing.
    assert feed(engine, cart, 2000.0) is None


def test_put_back_with_empty_cart_is_uncertain(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    feed(engine, cart, 1000.0)
    detection = feed(engine, cart, 1350.0)
    assert detection.direction == "put_back"
    assert detection.reason == "put_back_with_empty_cart"


def test_put_back_matches_items_in_cart(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    cart.add_item(catalog.get_by_sku("SW-200"))
    feed(engine, cart, 1000.0)
    detection = feed(engine, cart, 1200.0)
    assert detection.direction == "put_back"
    assert detection.sku == "SW-200"
    assert detection.quantity == 1


def test_put_back_more_than_in_cart_is_not_matched(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    cart.add_item(catalog.get_by_sku("SW-200"))
    feed(engine, cart, 1000.0)
    detection = feed(engine, cart, 1400.0)  # 2 sandwiches, only 1 in cart
    assert detection.reason == "no_catalog_match"
    assert detection.sku is None


def test_cooldown_suppresses_back_to_back_detections(catalog):
    engine = StableWeightEngine(make_settings(detection_cooldown_seconds=60.0), catalog)
    cart = TempCart()
    feed(engine, cart, 1000.0)
    assert feed(engine, cart, 650.0) is not None
    assert feed(engine, cart, 300.0) is None


def test_reset_sets_new_baseline(settings, catalog):
    engine = StableWeightEngine(settings, catalog)
    cart = TempCart()
    feed(engine, cart, 1000.0)
    engine.reset(initial_baseline_g=500.0)
    assert engine.baseline_weight_g == 500.0
    assert engine.is_weight_stable is False
    detection = feed(engine, cart, 150.0)
    assert detection.sku == "OJ-330"
