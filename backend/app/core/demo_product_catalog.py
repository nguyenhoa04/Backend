from __future__ import annotations

from decimal import Decimal
from typing import Final, TypedDict


class DemoProductDefinition(TypedDict):
    sku: str
    ai_class: str
    name: str
    unit_price: Decimal
    unit_weight_grams: float
    tolerance_grams: float
    expected_shelf: str
    initial_quantity: int
    unit: str


DEMO_PRODUCTS: Final[tuple[DemoProductDefinition, ...]] = (
    {
        "sku": "th_true_milk_110ml", "ai_class": "th_milk",
        "name": "TH true MILK 110ml", "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 113.0, "tolerance_grams": 10.0,
        "expected_shelf": "shelf_2", "initial_quantity": 1, "unit": "box",
    },
    {
        "sku": "milo_180ml", "ai_class": "milo",
        "name": "Milo 180ml", "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 190.0, "tolerance_grams": 12.0,
        "expected_shelf": "shelf_1", "initial_quantity": 2, "unit": "box",
    },
    {
        "sku": "pepsi_can_330ml", "ai_class": "pepsi",
        "name": "Pepsi lon 330ml", "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 335.0, "tolerance_grams": 20.0,
        "expected_shelf": "shelf_1", "initial_quantity": 2, "unit": "can",
    },
    {
        "sku": "pocky_strawberry_38g", "ai_class": "pocky",
        "name": "Pocky dâu 38g", "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 48.0, "tolerance_grams": 7.0,
        "expected_shelf": "shelf_2", "initial_quantity": 1, "unit": "box",
    },
    {
        "sku": "nabati_cheese_50g", "ai_class": "nabati",
        "name": "Nabati Wafer phô mai 50g", "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 52.0, "tolerance_grams": 7.0,
        "expected_shelf": "shelf_2", "initial_quantity": 1, "unit": "pack",
    },
)

def demo_products_for_cabinet(cabinet_code: str) -> tuple[DemoProductDefinition, ...]:
    """Installed four-SKU layout; keep TH's catalog/AI label for history only.

    The shared product catalog is not the cabinet's current stock. Excluding TH
    here lets the explicit seed remove its inventory/slot without deleting
    product, order or movement history or changing the trained model's labels.
    """
    return tuple(product for product in DEMO_PRODUCTS if product["sku"] != "th_true_milk_110ml")

AI_CLASS_TO_SKU: Final[dict[str, str]] = {
    product["ai_class"]: product["sku"] for product in DEMO_PRODUCTS
}

RETIRED_PRODUCT_SKUS: Final[frozenset[str]] = frozenset(
    {
        "banana", "orange", "red_apple", "dragon_fruit", "kiwi",
        "fanta_orange", "coca_cola", "mirinda", "pepsi",
        "th_true_milk", "pocky_strawberry", "milo", "th_milk",
        "ovaltine", "vinamilk_chocolate", "vinamilk_less_sugar",
    }
)

LEGACY_FRUIT_SKUS = RETIRED_PRODUCT_SKUS
DEMO_FRUIT_PRODUCTS = DEMO_PRODUCTS
