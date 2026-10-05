from dataclasses import replace

import pytest

from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, MILO, PEPSI, NABATI, TH
from final_reconciliation import FinalInventoryReconciler
from models import FusionStatus
from product_catalog import ProductCatalog
from shelf_config import load_default_shelf_configuration, expected_initial_weight


@pytest.mark.parametrize("counts", [{MILO: 1, PEPSI: 0}, {MILO: 0, PEPSI: 1}])
def test_milo_pepsi_513g_recovers_overcount_on_first_valid_frame(tmp_path, counts):
    shop = Shop(tmp_path / "ledger.db")
    weight = shop.submit("shelf_1", -513)
    candidate, = shop.complete(counts)
    assert shop.processor.cart.total_quantity == 0  # Solver cannot mutate a cart.
    confirmed = shop.commit([candidate])
    assert {result.sku_id: result.quantity for result in confirmed} == {MILO: 1, PEPSI: 1}
    assert all(result.status == FusionStatus.CONFIRMED for result in confirmed)
    assert all(result.evidence["recovery_mode"] == "weight_guided_visual_overcount_correction" for result in confirmed)
    assert all(result.evidence["candidate_solution_count"] == 1 for result in confirmed)
    assert shop.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 1}
    assert shop.processor.cart.total_quantity == 2 and shop.processor.cart.uncertain_events == 0
    assert len(shop.jobs) == 1 and shop.vision.state.status == "door_open"
    assert shop.processor.handle_weight(weight) == shop.processor.handle_vision(candidate) == []
    final = {shelf: shop.inventory(shelf, {MILO: 1, PEPSI: 1} if shelf == "shelf_1" else stock)
        for shelf, stock in shop.stock.items()}
    assert FinalInventoryReconciler(shop.catalog, shop.shelves).reconcile(
        session_id="shop", baseline=shop.vision.state.baseline,
        final=final, ledger_results=shop.processor.session_results(),
    ) == []
    shop.processor.start_session("shop")
    shop.vision = shop.coordinator()
    assert shop.vision.start_session("shop")
    assert shop.processor.cart.total_quantity == 2
    assert shop.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 1}
    # Normal +512g return uses the accounted 1/1 anchor, not raw camera 1/0.
    shop.submit("shelf_1", 512)
    returned = shop.commit(shop.complete({MILO: 2, PEPSI: 2}))
    assert len(returned) == 2 and all(result.status == FusionStatus.CONFIRMED for result in returned)
    assert shop.processor.cart.total_quantity == shop.processor.cart.uncertain_events == 0
    assert len(shop.sent) == 4
    final = {shelf: shop.inventory(shelf, stock) for shelf, stock in shop.stock.items()}
    assert FinalInventoryReconciler(shop.catalog, shop.shelves).reconcile(
        session_id="shop", baseline=shop.vision.state.baseline,
        final=final, ledger_results=shop.processor.session_results(),
    ) == []


@pytest.mark.parametrize("delta", [-190, -335, -700])
def test_correction_never_drops_visual_sku_identity_or_ignores_mass(tmp_path, delta):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", delta)
    assert shop.complete({MILO: 1, PEPSI: 0}) == []
    candidate, = shop.complete({MILO: 1, PEPSI: 0})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert shop.processor.cart.total_quantity == 0


def test_all_zero_occlusion_is_not_quantity_corrected(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -513)
    assert shop.complete({MILO: 0, PEPSI: 0}) == []
    candidate, = shop.complete({MILO: 0, PEPSI: 0})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED and shop.sent == []


def test_overcount_return_is_bounded_by_confirmed_cart(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -525)
    shop.commit(shop.complete({MILO: 1, PEPSI: 1}))
    shop.submit("shelf_1", 512)
    candidate, = shop.complete({MILO: 2, PEPSI: 3})
    returned = shop.commit([candidate])
    assert {result.sku_id: result.quantity for result in returned} == {MILO: 1, PEPSI: 1}
    assert shop.processor.cart.total_quantity == 0


def test_two_quantity_solutions_are_not_guessed(tmp_path):
    shelves = load_default_shelf_configuration()
    quantities = {MILO: 3, PEPSI: 2}
    shelves = replace(shelves, shelves={**shelves.shelves, "shelf_1": replace(
        shelves.shelves["shelf_1"], initial_quantities=quantities,
        expected_initial_weight_g=expected_initial_weight(quantities),
    )})
    shop = Shop(tmp_path / "ledger.db", shelves=shelves)
    # Broad EXISTING calibration admits both M1/P1 and M2/P1 at 513g.
    # The recovery must fail rather than choosing the smaller/nearest bundle.
    shop.fusion.catalog = ProductCatalog([replace(product, tolerance_grams=120)
        if product.sku == MILO else product for product in shop.catalog.all_products()])
    shop.submit("shelf_1", -513)
    assert shop.complete({MILO: 1, PEPSI: 0}) == []
    candidate, = shop.complete({MILO: 1, PEPSI: 0})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert rejected.evidence["candidate_solution_count"] == 2
    assert shop.processor.cart.total_quantity == 0


def test_nabati_th_false_loss_cannot_be_changed_to_nabati_only(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    stock = shop.stock["shelf_2"]
    shop.submit("shelf_2", -45.5)
    assert shop.complete({**stock, NABATI: 0, TH: 0}) == []
    candidate, = shop.complete({**stock, NABATI: 0, TH: 0})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED and shop.sent == []


def test_low_confidence_visible_anchor_is_not_quantity_corrected(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -513)
    result = replace(shop.inventory("shelf_1", {MILO: 1, PEPSI: 0}), confidences={MILO: .2})
    shop.jobs[-1][2].set_result(result)
    assert shop.vision.poll_interactions() == []
    result = replace(result, frame_sequences=(2, 3))
    shop.jobs[-1][2].set_result(result)
    candidate, = shop.vision.poll_interactions()
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert shop.processor.cart.total_quantity == 0


def test_zero_return_cart_does_not_allow_overcount_correction(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", 512)
    assert shop.complete({MILO: 3, PEPSI: 4}) == []
    candidate, = shop.complete({MILO: 3, PEPSI: 4})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert shop.processor.cart.total_quantity == 0


def test_overcount_return_fails_without_cart_quantity_provider(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -525)
    shop.commit(shop.complete({MILO: 1, PEPSI: 1}))
    shop.vision._cart_quantity_provider = None
    shop.submit("shelf_1", 512)
    assert shop.complete({MILO: 2, PEPSI: 3}) == []
    candidate, = shop.complete({MILO: 2, PEPSI: 3})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED and shop.processor.cart.total_quantity == 2


def test_correction_requires_trustworthy_previous_inventory_for_every_sku(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.vision.state.current["shelf_1"] = replace(shop.vision.state.current["shelf_1"],
        confidences={MILO: .2, PEPSI: .95})
    shop.submit("shelf_1", -513)
    assert shop.complete({MILO: 1, PEPSI: 0}) == []
    candidate, = shop.complete({MILO: 1, PEPSI: 0})
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert shop.processor.cart.total_quantity == 0


def test_restart_before_confirmed_ledger_commit_reuses_quantity_proof(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    weight = shop.submit("shelf_1", -513)
    original, = shop.complete({MILO: 1, PEPSI: 0})
    assert shop.processor.cart.total_quantity == 0
    shop.processor.start_session("shop")
    shop.vision = shop.coordinator()
    assert shop.vision.start_session("shop")
    recovered, = shop.vision.poll_interactions()
    assert recovered.candidate_id == original.candidate_id
    results = shop.commit([recovered])
    assert len(results) == 2 and all(result.status == FusionStatus.CONFIRMED for result in results)
    assert shop.processor.cart.total_quantity == 2
    assert shop.processor.handle_weight(weight) == shop.processor.handle_vision(original) == []


def test_restart_between_bundle_commit_and_vision_ack_repairs_raw_counts(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -513)
    candidate, = shop.complete({MILO: 1, PEPSI: 0})
    assert len(shop.processor.handle_vision(candidate)) == 2
    # Simulated power loss before acknowledge_interaction persisted the account.
    assert shop.ledger.load_vision_state("shop").current["shelf_1"]["counts"] == {MILO: 2, PEPSI: 2}
    shop.processor.start_session("shop")
    shop.vision = shop.coordinator()
    assert shop.vision.start_session("shop")
    assert shop.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 1}
    assert shop.vision.poll_interactions() == []
    assert shop.processor.cart.total_quantity == 2 and len(shop.sent) == 2
