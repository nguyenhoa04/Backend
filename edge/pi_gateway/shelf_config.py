from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


Point = tuple[float, float]
Polygon = tuple[Point, ...]


@dataclass(frozen=True)
class ProductZone:
    zone_id: str
    sku_id: str
    polygon: Polygon


@dataclass(frozen=True)
class ShelfDefinition:
    shelf_id: str
    expected_skus: tuple[str, ...]
    initial_quantities: dict[str, int]
    expected_initial_weight_g: float
    roi: Polygon = ()
    product_zones: tuple[ProductZone, ...] = ()


@dataclass(frozen=True)
class ShelfConfiguration:
    shelves: dict[str, ShelfDefinition]
    transition_roi: Polygon = ()
    gate_roi: Polygon = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def shelf_for_sku(self, sku_id: str) -> str | None:
        matches = [
            shelf_id
            for shelf_id, shelf in self.shelves.items()
            if sku_id in shelf.expected_skus
        ]
        return matches[0] if len(matches) == 1 else None

    def expected_skus(self, shelf_id: str) -> tuple[str, ...]:
        shelf = self.shelves.get(shelf_id)
        return shelf.expected_skus if shelf else ()

    @classmethod
    def from_json_file(cls, path: str) -> "ShelfConfiguration":
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        shelves: dict[str, ShelfDefinition] = {}
        for shelf_id, raw in payload.get("shelves", {}).items():
            product_zones = tuple(
                ProductZone(
                    zone_id=str(zone["zone_id"]),
                    sku_id=str(zone["sku_id"]),
                    polygon=_polygon(zone.get("polygon", []), required=True),
                )
                for zone in raw.get("product_zones", [])
            )
            quantities = {
                str(sku): int(quantity)
                for sku, quantity in raw.get("initial_quantities", {}).items()
            }
            shelves[str(shelf_id)] = ShelfDefinition(
                shelf_id=str(shelf_id),
                expected_skus=tuple(str(sku) for sku in raw.get("expected_skus", [])),
                initial_quantities=quantities,
                expected_initial_weight_g=(
                    float(raw["expected_initial_weight_g"])
                    if "expected_initial_weight_g" in raw
                    else expected_initial_weight(quantities)
                ),
                roi=_polygon(raw.get("roi", []), required=False),
                product_zones=product_zones,
            )
        if not shelves:
            raise ValueError("shelves must contain at least one shelf")
        return cls(
            shelves=shelves,
            transition_roi=_polygon(payload.get("transition_roi", []), required=True),
            gate_roi=_polygon(payload.get("gate_roi", []), required=True),
            metadata=dict(payload.get("metadata", {})),
        )


def load_default_shelf_configuration() -> ShelfConfiguration:
    return ShelfConfiguration(
        shelves={
            "shelf_1": ShelfDefinition(
                shelf_id="shelf_1",
                expected_skus=("milo_180ml", "pepsi_can_330ml"),
                initial_quantities={"milo_180ml": 2, "pepsi_can_330ml": 2},
                expected_initial_weight_g=expected_initial_weight(
                    {"milo_180ml": 2, "pepsi_can_330ml": 2}
                ),
            ),
            "shelf_2": ShelfDefinition(
                shelf_id="shelf_2",
                expected_skus=("nabati_cheese_50g", "pocky_strawberry_38g", "th_true_milk_110ml"),
                initial_quantities={
                    "nabati_cheese_50g": 3, "pocky_strawberry_38g": 3, "th_true_milk_110ml": 3,
                },
                expected_initial_weight_g=expected_initial_weight({
                    "nabati_cheese_50g": 3, "pocky_strawberry_38g": 3, "th_true_milk_110ml": 3,
                }),
            ),
        }
    )


def expected_initial_weight(quantities: dict[str, int]) -> float:
    # Local import avoids the catalog/configuration import cycle. Seed weight is
    # reference data only; unlock still validates vision against live backend stock.
    from product_catalog import PRODUCT_CATALOG

    return sum(
        PRODUCT_CATALOG[sku]["unit_weight_grams"] * quantity
        for sku, quantity in quantities.items()
    )


def normalize_shelf_id(value: int | str) -> str:
    if isinstance(value, int):
        return f"shelf_{value}"
    normalized = value.strip().lower()
    if normalized.isdigit():
        return f"shelf_{normalized}"
    return normalized


def _polygon(raw: Any, *, required: bool) -> Polygon:
    if not raw and not required:
        return ()
    if not isinstance(raw, list) or len(raw) < 3:
        raise ValueError("ROI polygon must contain at least three points")
    polygon = tuple((float(point[0]), float(point[1])) for point in raw)
    if any(x < 0 or x > 1 or y < 0 or y > 1 for x, y in polygon):
        raise ValueError("ROI coordinates must be normalized to 0..1")
    return polygon
