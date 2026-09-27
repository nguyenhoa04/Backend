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
    unit: str


# Demo data only. Runtime cart/order logic reads products from cabinet_inventory
# and does not assume that this collection always contains exactly five items.
DEMO_PRODUCTS: Final[tuple[DemoProductDefinition, ...]] = (
    {
        "sku": "milo",
        "ai_class": "milo",
        "name": "Milo",
        "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 110.0,
        "tolerance_grams": 10.0,
        "unit": "box",
    },
    {
        "sku": "th_milk",
        "ai_class": "th_milk",
        "name": "TH Milk",
        "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 113.0,
        "tolerance_grams": 10.0,
        "unit": "box",
    },
    {
        "sku": "ovaltine",
        "ai_class": "ovaltine",
        "name": "Ovaltine",
        "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 183.0,
        "tolerance_grams": 10.0,
        "unit": "box",
    },
    {
        "sku": "vinamilk_chocolate",
        "ai_class": "vinamilk_chocolate",
        "name": "Vinamilk Chocolate",
        "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 188.0,
        "tolerance_grams": 10.0,
        "unit": "box",
    },
    {
        "sku": "vinamilk_less_sugar",
        "ai_class": "vinamilk_less_sugar",
        "name": "Vinamilk Less Sugar",
        "unit_price": Decimal("12000.00"),
        "unit_weight_grams": 187.0,
        "tolerance_grams": 10.0,
        "unit": "box",
    },
)

AI_CLASS_TO_SKU: Final[dict[str, str]] = {
    product["ai_class"]: product["sku"] for product in DEMO_PRODUCTS
}

RETIRED_PRODUCT_SKUS: Final[frozenset[str]] = frozenset(
    {
        "banana",
        "orange",
        "red_apple",
        "dragon_fruit",
        "kiwi",
        "fanta_orange",
        "coca_cola",
        "mirinda",
        "pepsi",
        "th_true_milk",
        "pocky_strawberry",
    }
)

# Backward-compatible import name for older seed scripts.
LEGACY_FRUIT_SKUS = RETIRED_PRODUCT_SKUS

# Backward-compatible import name. The values are the current product catalog.
DEMO_FRUIT_PRODUCTS = DEMO_PRODUCTS
