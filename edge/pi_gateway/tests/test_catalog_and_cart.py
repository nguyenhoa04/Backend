from gateway.temp_cart import TempCart


def test_exact_single_unit_match(catalog):
    match = catalog.find_best_match(350.0)
    assert match.product.sku == "OJ-330"
    assert match.quantity == 1
    assert match.residual_g == 0.0


def test_multi_unit_match(catalog):
    match = catalog.find_best_match(110.0)  # 2 x Chocolate Bar 55g
    assert match.product.sku == "CB-50"
    assert match.quantity == 2


def test_no_match_outside_tolerance(catalog):
    assert catalog.find_best_match(275.0) is None


def test_max_quantity_limits_multiples(catalog):
    assert catalog.find_best_match(4 * 55.0, max_quantity=3) is None
    assert catalog.find_best_match(4 * 55.0, max_quantity=4).quantity == 4


def test_candidates_restrict_search(catalog):
    sandwich = catalog.get_by_sku("SW-200")
    match = catalog.find_best_match(350.0, candidate_products=[sandwich])
    assert match is None


def test_empty_candidate_list_matches_nothing(catalog):
    assert catalog.find_best_match(350.0, candidate_products=[]) is None


def test_cart_add_remove_and_totals(catalog):
    cart = TempCart()
    juice = catalog.get_by_sku("OJ-330")
    bar = catalog.get_by_sku("CB-50")

    cart.add_item(juice, 2)
    cart.add_item(bar)
    assert cart.total_quantity == 3
    assert cart.subtotal == 2 * 25000 + 20000
    assert cart.quantity_of("OJ-330") == 2

    assert cart.remove_item("OJ-330") is True
    assert cart.quantity_of("OJ-330") == 1
    assert cart.remove_item("OJ-330", 5) is True
    assert cart.quantity_of("OJ-330") == 0
    assert cart.remove_item("OJ-330") is False
    assert cart.remove_item("CB-50", 0) is False
    assert not cart.is_empty()


def test_cart_ignores_non_positive_add(catalog):
    cart = TempCart()
    cart.add_item(catalog.get_by_sku("OJ-330"), 0)
    assert cart.is_empty()


def test_cart_items_returns_copies(catalog):
    cart = TempCart()
    cart.add_item(catalog.get_by_sku("OJ-330"))
    cart.items()[0].quantity = 99
    assert cart.quantity_of("OJ-330") == 1


def test_cart_payloads(catalog):
    cart = TempCart()
    cart.add_item(catalog.get_by_sku("SW-200"), 2)
    cart.increment_uncertain()

    finalize = cart.to_finalize_payload(source="src", confidence=0.9, note="n")
    assert finalize == {
        "items": [{"product_id": None, "sku": "SW-200", "name": "Sandwich", "quantity": 2, "unit_price": 35000}],
        "source": "src",
        "confidence": 0.9,
        "note": "n",
    }

    snapshot = cart.to_temp_cart_payload("s-1", "v1")
    assert snapshot["session_id"] == "s-1"
    assert snapshot["snapshot_version"] == "v1"
    assert snapshot["total_quantity"] == 2
    assert snapshot["items"][0]["unit_weight_grams"] == 200.0
    assert cart.uncertain_events == 1

    cart.clear()
    assert cart.is_empty()
    assert cart.uncertain_events == 0
