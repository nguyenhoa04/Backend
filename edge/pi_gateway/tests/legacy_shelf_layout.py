"""Explicit historical layout for generic two-shelf regression scenarios.

These tests deliberately exercise snacks on shelf 1 / drinks on shelf 2;
the installed single-shelf demo must not determine their fixture placement.
"""
from product_catalog import PRODUCT_CATALOG, load_default_catalog
from shelf_config import ShelfConfiguration, ShelfDefinition, load_default_shelf_configuration, expected_initial_weight
from dataclasses import replace


def previous_demo_shelf_configuration():
    """Explicit former snack/TH layout for historic recovery regressions."""
    shelves = load_default_shelf_configuration()
    quantities = {"nabati_cheese_50g": 1, "pocky_strawberry_38g": 1, "th_true_milk_110ml": 2}
    return replace(shelves, shelves={**shelves.shelves, "shelf_2": replace(
        shelves.shelves["shelf_2"], expected_skus=tuple(quantities),
        initial_quantities=quantities, expected_initial_weight_g=expected_initial_weight(quantities),
    )})


def legacy_shelf_configuration():
    quantities = {
        "shelf_1": {"nabati_cheese_50g": 3, "pocky_strawberry_38g": 3, "th_true_milk_110ml": 3},
        "shelf_2": {"milo_180ml": 4, "pepsi_can_330ml": 2},
    }
    return ShelfConfiguration(shelves={
        shelf: ShelfDefinition(
            shelf_id=shelf, expected_skus=tuple(stock), initial_quantities=stock,
            expected_initial_weight_g=sum(PRODUCT_CATALOG[sku]["unit_weight_grams"] * count
                                          for sku, count in stock.items()),
        )
        for shelf, stock in quantities.items()
    })


def legacy_catalog(shelves=None):
    return load_default_catalog(shelves or legacy_shelf_configuration())
