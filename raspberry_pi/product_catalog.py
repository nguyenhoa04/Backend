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
    ai_class: str | None = None  # exact label emitted by the AI model


# ─────────────────────────────────────────────
# 2.  Catalog  ← edit this for your demo
# ─────────────────────────────────────────────

CATALOG: list[Product] = [
    Product(
        sku="milo",
        ai_class="milo",
        name="Milo",
        unit_price=12_000,
        unit_weight_grams=110.0,
        tolerance_grams=10.0,
    ),
    Product(
        sku="th_milk",
        ai_class="th_milk",
        name="TH Milk",
        unit_price=12_000,
        unit_weight_grams=113.0,
        tolerance_grams=10.0,
    ),
    Product(
        sku="ovaltine",
        ai_class="ovaltine",
        name="Ovaltine",
        unit_price=12_000,
        unit_weight_grams=183.0,
        tolerance_grams=10.0,
    ),
    Product(
        sku="vinamilk_chocolate",
        ai_class="vinamilk_chocolate",
        name="Vinamilk Chocolate",
        unit_price=12_000,
        unit_weight_grams=188.0,
        tolerance_grams=10.0,
    ),
    Product(
        sku="vinamilk_less_sugar",
        ai_class="vinamilk_less_sugar",
        name="Vinamilk Less Sugar",
        unit_price=12_000,
        unit_weight_grams=187.0,
        tolerance_grams=10.0,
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


def get_by_ai_class(ai_class: str) -> Optional[Product]:
    """Map an exact model label to its business product."""
    normalized = ai_class.strip().lower()
    for product in CATALOG:
        if product.ai_class and product.ai_class.lower() == normalized:
            return product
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
    print(f"{'SKU':<24} {'Name':<25} {'Weight':>8} {'±':>5} {'Price':>8}")
    print("-" * 76)
    for p in CATALOG:
        print(f"{p.sku:<24} {p.name:<25} {p.unit_weight_grams:>7.0f}g "
              f"{p.tolerance_grams:>4.0f}g {p.unit_price:>8,}")

    print("\n=== find_candidates demo ===")
    test_deltas = [110.0, 113.0, 183.0, 188.0, 187.0, 999.0]
    for d in test_deltas:
        matches = find_candidates(d)
        if matches:
            top = matches[0]
            print(f"  delta={d:>6.0f}g → {top.product.name} ×{top.quantity}"
                  f"  residual={top.residual:.1f}g  score={top.confidence_score:.2f}")
        else:
            print(f"  delta={d:>6.0f}g → NO MATCH")
