"""
product_catalog.py
------------------
Static product weight catalog for the Smart Grab-and-Go Vending Cabinet.

Edit CATALOG to match your actual demo products.
Each product has a weight tolerance (±grams) used when matching loadcell deltas.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# ─────────────────────────────────────────────
# 1.  Product dataclass
# ─────────────────────────────────────────────

@dataclass(frozen=True)
class Product:
    """Immutable product definition stored in the catalog."""
    sku: str
    name: str
    unit_price: int           # local currency (e.g. VND)
    unit_weight_grams: float  # expected weight of ONE unit
    tolerance_grams: float    # acceptable ± variance for matching


# ─────────────────────────────────────────────
# 2.  Catalog  ← edit this for your demo
# ─────────────────────────────────────────────

CATALOG: list[Product] = [
    Product(
        sku="OJ-330",
        name="Orange Juice 330ml",
        unit_price=25_000,
        unit_weight_grams=350.0,
        tolerance_grams=20.0,
    ),
    Product(
        sku="SW-200",
        name="Sandwich",
        unit_price=35_000,
        unit_weight_grams=200.0,
        tolerance_grams=15.0,
    ),
    Product(
        sku="WB-500",
        name="Water Bottle 500ml",
        unit_price=10_000,
        unit_weight_grams=520.0,
        tolerance_grams=25.0,
    ),
    Product(
        sku="YG-150",
        name="Yogurt 150g",
        unit_price=15_000,
        unit_weight_grams=165.0,
        tolerance_grams=12.0,
    ),
    Product(
        sku="CB-50",
        name="Chocolate Bar 50g",
        unit_price=20_000,
        unit_weight_grams=55.0,
        tolerance_grams=8.0,
    ),
]


# ─────────────────────────────────────────────
# 3.  Lookup helpers
# ─────────────────────────────────────────────

def get_by_sku(sku: str) -> Optional[Product]:
    """Return a Product by SKU, or None if not found."""
    for p in CATALOG:
        if p.sku == sku:
            return p
    return None


def all_skus() -> list[str]:
    """Return list of all registered SKUs."""
    return [p.sku for p in CATALOG]


# ─────────────────────────────────────────────
# 4.  Delta matching
# ─────────────────────────────────────────────

@dataclass
class CatalogCandidate:
    product: Product
    quantity: int
    residual: float           # grams away from perfect match (lower = better)

    @property
    def confidence_score(self) -> float:
        """
        0.0 (bad) → 1.0 (perfect).
        Residual of 0 → score 1.0; residual at tolerance limit → score 0.0.
        """
        return max(0.0, 1.0 - self.residual / self.product.tolerance_grams)


def find_candidates(
    abs_delta: float,
    products: Optional[list[Product]] = None,
    max_qty: int = 3,
) -> list[CatalogCandidate]:
    """
    Find all (product, quantity) pairs whose expected weight is within tolerance
    of abs_delta.

    Args:
        abs_delta : Absolute weight change in grams (always positive).
        products  : Subset to search; defaults to full CATALOG.
        max_qty   : Maximum quantity hypothesis to test per product (1…max_qty).

    Returns:
        Candidates sorted by residual ascending (best match first).
        Empty list if nothing matches.
    """
    if products is None:
        products = CATALOG

    if abs_delta <= 0:
        return []

    candidates: list[CatalogCandidate] = []

    for product in products:
        for n in range(1, max_qty + 1):
            expected = n * product.unit_weight_grams
            residual = abs(abs_delta - expected)
            if residual <= product.tolerance_grams:
                candidates.append(CatalogCandidate(product, n, residual))

    # Primary sort: residual ascending (closest match first)
    # Secondary sort: quantity ascending (prefer fewer items over many)
    candidates.sort(key=lambda c: (c.residual, c.quantity))
    return candidates


def best_candidate(
    abs_delta: float,
    products: Optional[list[Product]] = None,
    max_qty: int = 3,
) -> Optional[CatalogCandidate]:
    """Convenience wrapper — returns only the single best match, or None."""
    results = find_candidates(abs_delta, products, max_qty)
    return results[0] if results else None


# ─────────────────────────────────────────────
# 5.  Quick self-test
# ─────────────────────────────────────────────

if __name__ == "__main__":
    print("=== Product Catalog Self-Test ===\n")
    print(f"{'SKU':<10} {'Name':<25} {'Weight':>8} {'±':>5} {'Price':>8}")
    print("-" * 62)
    for p in CATALOG:
        print(f"{p.sku:<10} {p.name:<25} {p.unit_weight_grams:>7.0f}g "
              f"{p.tolerance_grams:>4.0f}g {p.unit_price:>8,}")

    print("\n=== find_candidates demo ===")
    test_deltas = [350.0, 700.0, 200.0, 1040.0, 30.0, 999.0]
    for d in test_deltas:
        matches = find_candidates(d)
        if matches:
            top = matches[0]
            print(f"  delta={d:>6.0f}g → {top.product.name} ×{top.quantity}"
                  f"  residual={top.residual:.1f}g  score={top.confidence_score:.2f}")
        else:
            print(f"  delta={d:>6.0f}g → NO MATCH")
