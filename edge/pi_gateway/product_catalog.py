from __future__ import annotations

from dataclasses import replace
import math

from models import ProductCatalogItem
from shelf_config import ShelfConfiguration, load_default_shelf_configuration


PRODUCT_CATALOG = {
    "th_true_milk_110ml": {
        "sku": "th_true_milk_110ml",
        "ai_class": "th_milk",
        "name": "TH true MILK 110ml",
        "unit_price": 12_000,
        "unit_weight_grams": 113.0,
        "tolerance_grams": 10.0,
    },
    "milo_180ml": {
        "sku": "milo_180ml",
        "ai_class": "milo",
        "name": "Milo 180ml",
        "unit_price": 12_000,
        "unit_weight_grams": 190.0,
        "tolerance_grams": 12.0,
    },
    "pepsi_can_330ml": {
        "sku": "pepsi_can_330ml",
        "ai_class": "pepsi",
        "name": "Pepsi lon 330ml",
        "unit_price": 12_000,
        "unit_weight_grams": 335.0,
        "tolerance_grams": 20.0,
    },
    "pocky_strawberry_38g": {
        "sku": "pocky_strawberry_38g",
        "ai_class": "pocky",
        "name": "Pocky dâu 38g",
        "unit_price": 12_000,
        "unit_weight_grams": 48.0,
        "tolerance_grams": 7.0,
    },
    "nabati_cheese_50g": {
        "sku": "nabati_cheese_50g",
        "ai_class": "nabati",
        "name": "Nabati Wafer phô mai 50g",
        "unit_price": 12_000,
        "unit_weight_grams": 52.0,
        "tolerance_grams": 7.0,
    },
}


class ProductCatalog:
    def __init__(self, products: list[ProductCatalogItem]) -> None:
        self._products = list(products)
        self._by_sku = {product.sku.strip().lower(): product for product in products}
        self._by_ai_class = {
            product.ai_class.strip().lower(): product
            for product in products
            if product.ai_class
        }

    def all_products(self) -> list[ProductCatalogItem]:
        return list(self._products)

    def get_by_sku(self, sku: str) -> ProductCatalogItem | None:
        return self._by_sku.get(sku.strip().lower())

    def get_by_ai_class(self, ai_class: str) -> ProductCatalogItem | None:
        return self._by_ai_class.get(ai_class.strip().lower())

    def resolve_product(self, identifier: str) -> ProductCatalogItem | None:
        """Resolve a canonical SKU or an Edge Impulse class to one product."""
        normalized = identifier.strip().lower()
        return self._by_sku.get(normalized) or self._by_ai_class.get(normalized)

    def products_for_shelf(self, shelf_id: str) -> list[ProductCatalogItem]:
        return [product for product in self._products if product.expected_shelf == shelf_id]

    def apply_weight_calibration(self, metadata: dict[str, dict]) -> None:
        """Atomically install validated backend calibration at a session boundary.

        No SKU/label/price/shelf changes, tolerance widening, or learning from
        unmatched weights. Fusion, quantity recovery and reconciliation share
        this catalog object and therefore the same calibration.
        """
        updated = {}
        fields = {
            "unit_weight_grams": "unit_weight_grams",
            "weight_tolerance_grams": "tolerance_grams",
            "weight_mean_grams": "calibration_mean_g",
            "weight_std_dev_grams": "calibration_std_dev_g",
            "weight_min_grams": "calibration_min_g",
            "weight_max_grams": "calibration_max_g",
        }
        if not isinstance(metadata, dict):
            raise ValueError("Weight calibration must be an SKU mapping")
        for sku, raw in metadata.items():
            product = self.get_by_sku(sku) if isinstance(sku, str) else None
            if product is None or not isinstance(raw, dict):
                raise ValueError(f"Invalid weight calibration for {sku}")
            values = {}
            for key, attribute in fields.items():
                value = raw.get(key)
                if value is None and key not in {"unit_weight_grams", "weight_tolerance_grams"}:
                    values[attribute] = None
                    continue
                if type(value) not in {int, float} or not math.isfinite(value) or value < 0:
                    raise ValueError(f"Invalid {key} for {sku}")
                if value == 0 and key in {"unit_weight_grams", "weight_tolerance_grams", "weight_mean_grams"}:
                    raise ValueError(f"Non-positive {key} for {sku}")
                values[attribute] = float(value)
            samples = raw.get("weight_sample_count", 0)
            if type(samples) is not int or samples < 0:
                raise ValueError(f"Invalid weight_sample_count for {sku}")
            mean = values["calibration_mean_g"] or values["unit_weight_grams"]
            minimum, maximum = values["calibration_min_g"], values["calibration_max_g"]
            if (minimum is not None and minimum > mean) or (maximum is not None and maximum < mean):
                raise ValueError(f"Inconsistent weight calibration range for {sku}")
            updated[product.sku] = replace(product, **values, calibration_sample_count=samples)
        products = [updated.get(product.sku, product) for product in self._products]
        self._products = products
        self._by_sku = {product.sku.strip().lower(): product for product in products}
        self._by_ai_class = {product.ai_class.strip().lower(): product for product in products if product.ai_class}

def load_default_catalog(
    shelves: ShelfConfiguration | None = None,
) -> ProductCatalog:
    shelf_configuration = shelves or load_default_shelf_configuration()
    return ProductCatalog(
        [
            ProductCatalogItem(
                sku=item["sku"],
                name=item["name"],
                unit_price=item["unit_price"],
                unit_weight_grams=item["unit_weight_grams"],
                tolerance_grams=item["tolerance_grams"],
                ai_class=item["ai_class"],
                expected_shelf=shelf_configuration.shelf_for_sku(item["sku"]),
            )
            for item in PRODUCT_CATALOG.values()
        ]
    )
