from __future__ import annotations

from dataclasses import dataclass

from models import ProductCatalogItem


PRODUCT_CATALOG = {
    "milo": {
        "sku": "milo",
        "ai_class": "milo",
        "name": "Milo",
        "unit_price": 12000,
        "unit_weight_grams": 110.0,
        "tare_weight_grams": 0.0,
        "tolerance_grams": 10.0,
    },
    "th_milk": {
        "sku": "th_milk",
        "ai_class": "th_milk",
        "name": "TH Milk",
        "unit_price": 12000,
        "unit_weight_grams": 113.0,
        "tare_weight_grams": 0.0,
        "tolerance_grams": 10.0,
    },
    "ovaltine": {
        "sku": "ovaltine",
        "ai_class": "ovaltine",
        "name": "Ovaltine",
        "unit_price": 12000,
        "unit_weight_grams": 183.0,
        "tare_weight_grams": 0.0,
        "tolerance_grams": 10.0,
    },
    "vinamilk_chocolate": {
        "sku": "vinamilk_chocolate",
        "ai_class": "vinamilk_chocolate",
        "name": "Vinamilk Chocolate",
        "unit_price": 12000,
        "unit_weight_grams": 188.0,
        "tare_weight_grams": 0.0,
        "tolerance_grams": 10.0,
    },
    "vinamilk_less_sugar": {
        "sku": "vinamilk_less_sugar",
        "ai_class": "vinamilk_less_sugar",
        "name": "Vinamilk Less Sugar",
        "unit_price": 12000,
        "unit_weight_grams": 187.0,
        "tare_weight_grams": 0.0,
        "tolerance_grams": 10.0,
    },
}


@dataclass(frozen=True)
class CatalogMatch:
    product: ProductCatalogItem
    quantity: int
    residual_g: float


class ProductCatalog:
    def __init__(self, products: list[ProductCatalogItem]) -> None:
        self._products = list(products)
        self._by_sku = {product.sku: product for product in products}
        self._by_ai_class = {
            product.ai_class.strip().lower(): product
            for product in products
            if product.ai_class
        }

    def all_products(self) -> list[ProductCatalogItem]:
        return list(self._products)

    def get_by_sku(self, sku: str) -> ProductCatalogItem | None:
        return self._by_sku.get(sku)

    def get_by_ai_class(self, ai_class: str) -> ProductCatalogItem | None:
        return self._by_ai_class.get(ai_class.strip().lower())

    def find_best_match(
        self,
        abs_delta_g: float,
        *,
        max_quantity: int = 3,
        candidate_products: list[ProductCatalogItem] | None = None,
    ) -> CatalogMatch | None:
        products = candidate_products or self._products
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
                sku=item["sku"],
                name=item["name"],
                unit_price=item["unit_price"],
                unit_weight_grams=item["unit_weight_grams"],
                tolerance_grams=item["tolerance_grams"],
                ai_class=item["ai_class"],
            )
            for item in PRODUCT_CATALOG.values()
        ]
    )
