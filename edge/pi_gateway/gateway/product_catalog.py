from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from .models import ProductCatalogItem


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CatalogMatch:
    product: ProductCatalogItem
    quantity: int
    residual_g: float


class ProductCatalog:
    def __init__(self, products: list[ProductCatalogItem]) -> None:
        self._products = list(products)
        self._by_sku = {product.sku: product for product in products}
        self._by_vision_label = {product.vision_label: product for product in products if product.vision_label}

    def products(self) -> list[ProductCatalogItem]:
        return list(self._products)

    def get_by_sku(self, sku: str) -> ProductCatalogItem | None:
        return self._by_sku.get(sku)

    def get_by_vision_label(self, label: str) -> ProductCatalogItem | None:
        return self._by_vision_label.get(label)

    def find_best_match(
        self,
        abs_delta_g: float,
        *,
        max_quantity: int = 3,
        candidate_products: list[ProductCatalogItem] | None = None,
    ) -> CatalogMatch | None:
        products = self._products if candidate_products is None else candidate_products
        best: CatalogMatch | None = None

        for product in products:
            for quantity in range(1, max_quantity + 1):
                expected = product.unit_weight_grams * quantity
                residual = abs(abs_delta_g - expected)
                if residual > product.tolerance_grams:
                    continue
                match = CatalogMatch(product=product, quantity=quantity, residual_g=round(residual, 2))
                if best is None or (match.residual_g, match.quantity) < (best.residual_g, best.quantity):
                    best = match

        return best


def load_default_catalog() -> ProductCatalog:
    return ProductCatalog(
        [
            ProductCatalogItem(
                sku="OJ-330",
                name="Orange Juice 330ml",
                unit_price=25000,
                unit_weight_grams=350.0,
                tolerance_grams=20.0,
            ),
            ProductCatalogItem(
                sku="SW-200",
                name="Sandwich",
                unit_price=35000,
                unit_weight_grams=200.0,
                tolerance_grams=15.0,
            ),
            ProductCatalogItem(
                sku="WB-500",
                name="Water Bottle 500ml",
                unit_price=10000,
                unit_weight_grams=520.0,
                tolerance_grams=25.0,
            ),
            ProductCatalogItem(
                sku="YG-150",
                name="Yogurt 150g",
                unit_price=15000,
                unit_weight_grams=165.0,
                tolerance_grams=12.0,
            ),
            ProductCatalogItem(
                sku="CB-50",
                name="Chocolate Bar 50g",
                unit_price=20000,
                unit_weight_grams=55.0,
                tolerance_grams=8.0,
            ),
        ]
    )


def load_catalog(path: str | None) -> ProductCatalog:
    """Load products from a JSON file (a list of product objects), or the built-in demo catalog."""
    if not path:
        return load_default_catalog()

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = raw["products"] if isinstance(raw, dict) else raw
    products = [
        ProductCatalogItem(
            sku=entry["sku"],
            name=entry["name"],
            unit_price=int(entry["unit_price"]),
            unit_weight_grams=float(entry.get("unit_weight_grams") or 0.0),
            tolerance_grams=float(entry.get("tolerance_grams") or 0.0),
            product_id=entry.get("product_id"),
            vision_label=entry.get("vision_label"),
        )
        for entry in entries
    ]
    skus = [product.sku for product in products]
    if len(set(skus)) != len(skus):
        raise ValueError(f"Duplicate SKUs in {path}")
    labels = [product.vision_label for product in products if product.vision_label]
    if len(set(labels)) != len(labels):
        raise ValueError(f"Duplicate vision labels in {path}")
    logger.info("Loaded %d products from %s", len(products), path)
    return ProductCatalog(products)
