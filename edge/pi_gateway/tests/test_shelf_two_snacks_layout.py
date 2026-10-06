from concurrent.futures import Future

import pytest

from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, NABATI, POCKY, TH
from final_reconciliation import FinalInventoryReconciler
from models import FusionStatus
from shelf_config import load_default_shelf_configuration


def baseline(shop, counts):
    shop.vision.end_session()
    shop.processor.start_session("snacks")
    shop.vision.start_session("snacks")
    future = Future()
    future.set_result(shop.stock)
    shop.vision._inventory_provider = lambda: future
    assert shop.vision.request_baseline()
    for shelf, _, job in shop.jobs:
        if not job.done():
            job.set_result(shop.inventory(shelf, counts if shelf == "shelf_2" else shop.stock[shelf]))
    return shop.vision.poll_baseline()


@pytest.mark.parametrize("sku,delta", [(NABATI, -45.5), (POCKY, -48)])
def test_snacks_baseline_pickup_return_restart_and_final_without_th(tmp_path, sku, delta):
    shop = Shop(tmp_path / "ledger.db", shelves=load_default_shelf_configuration())
    stock = shop.stock["shelf_2"]
    assert stock == {NABATI: 1, POCKY: 1}
    assert baseline(shop, stock)
    assert shop.vision.state.baseline["shelf_2"].counts == stock
    assert shop.catalog.get_by_sku(TH).expected_shelf is None
    weight = shop.submit("shelf_2", delta)
    candidates = shop.complete({**stock, sku: 0})
    pickup, = shop.commit(candidates)
    assert pickup.status == FusionStatus.CONFIRMED
    assert shop.processor.cart.quantity_of(sku) == 1
    assert shop.processor.handle_weight(weight) == []
    assert shop.processor.handle_vision(candidates[0]) == []
    shop.vision = shop.coordinator()
    assert shop.vision.start_session("snacks")
    shop.processor.start_session("snacks")
    assert shop.processor.cart.quantity_of(sku) == 1
    assert shop.vision.state.current["shelf_2"].counts == {**stock, sku: 0}
    shop.submit("shelf_2", -delta)
    returned, = shop.commit(shop.complete(stock))
    assert returned.status == FusionStatus.CONFIRMED
    assert shop.processor.cart.total_quantity == shop.processor.cart.uncertain_events == 0
    assert len(shop.sent) == 2
    final = {shelf: shop.inventory(shelf, counts) for shelf, counts in shop.stock.items()}
    assert FinalInventoryReconciler(shop.catalog, shop.shelves).reconcile(
        session_id="snacks", baseline=shop.vision.state.baseline,
        final=final, ledger_results=shop.processor.session_results(),
    ) == []


@pytest.mark.parametrize("counts", [
    {NABATI: 0, POCKY: 1}, {NABATI: 0, POCKY: 0}, {NABATI: 1, POCKY: 1, TH: 1},
])
def test_snacks_baseline_still_rejects_missing_stock_and_uninstalled_product(tmp_path, counts):
    shop = Shop(tmp_path / "ledger.db", shelves=load_default_shelf_configuration())
    assert baseline(shop, counts) is False
    assert not shop.vision.state.baseline_valid
    assert shop.processor.cart.total_quantity == 0
