from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError
from app.models.cabinet_inventory import CabinetInventory
from app.repositories.cabinet_inventory_repository import CabinetInventoryRepository
from app.schemas.order import OrderItemInput
from app.schemas.session import FinalizeCartItem, FinalizeCartRequest
from app.schemas.temp_cart_telemetry import TempCartTelemetryItem, TempCartTelemetryRequest


class CartInventoryService:
    """Resolve device cart data against the cabinet's configured inventory."""

    def __init__(self, db: Session) -> None:
        self.inventory_repository = CabinetInventoryRepository(db)

    def normalize_temp_cart(
        self,
        cabinet_id: UUID,
        payload: TempCartTelemetryRequest,
    ) -> TempCartTelemetryRequest:
        catalog = self._catalog_by_sku(cabinet_id)
        if not catalog:
            # Compatibility for old test/demo cabinets that have no catalog yet.
            if any(
                item.name is None
                or item.unit_price is None
                or item.unit_weight_grams is None
                for item in payload.items
            ):
                raise BusinessValidationError(
                    "SKU-only temp cart requires backend cabinet inventory metadata."
                )
            return payload

        resolved: list[TempCartTelemetryItem] = []
        seen: set[str] = set()
        for item in payload.items:
            inventory_item = self._resolve_item(catalog, item.sku, seen)
            self._ensure_stock(inventory_item, item.quantity)
            if item.quantity == 0:
                continue
            resolved.append(
                TempCartTelemetryItem(
                    product_id=inventory_item.product_id,
                    sku=inventory_item.product.sku,
                    name=inventory_item.product.name,
                    quantity=item.quantity,
                    unit_price=int(inventory_item.product.unit_price),
                    unit_weight_grams=inventory_item.product.unit_weight_grams,
                )
            )

        return payload.model_copy(
            update={
                "items": resolved,
                "total_quantity": sum(item.quantity for item in resolved),
            }
        )

    def normalize_finalize_request(
        self,
        cabinet_id: UUID,
        payload: FinalizeCartRequest,
    ) -> FinalizeCartRequest:
        catalog = self._catalog_by_sku(cabinet_id)
        if not catalog:
            if any(item.name is None or item.unit_price is None for item in payload.items):
                raise BusinessValidationError(
                    "SKU-only finalization requires backend cabinet inventory metadata."
                )
            return payload

        resolved: list[FinalizeCartItem] = []
        seen: set[str] = set()
        for item in payload.items:
            inventory_item = self._resolve_item(catalog, item.sku, seen)
            self._ensure_stock(inventory_item, item.quantity)
            resolved.append(
                FinalizeCartItem(
                    product_id=inventory_item.product_id,
                    sku=inventory_item.product.sku,
                    name=inventory_item.product.name,
                    quantity=item.quantity,
                    unit_price=inventory_item.product.unit_price,
                )
            )
        return payload.model_copy(update={"items": resolved})

    def resolve_order_items(
        self,
        cabinet_id: UUID,
        items: Sequence[OrderItemInput],
    ) -> tuple[list[OrderItemInput], list[tuple[CabinetInventory, int]]]:
        catalog = self._catalog_by_sku(cabinet_id)
        if not catalog:
            return list(items), []

        resolved: list[OrderItemInput] = []
        reservations: list[tuple[CabinetInventory, int]] = []
        seen: set[str] = set()
        for item in items:
            inventory_item = self._resolve_item(catalog, item.sku_snapshot, seen)
            self._ensure_stock(inventory_item, item.quantity)
            resolved.append(
                OrderItemInput(
                    product_id=inventory_item.product_id,
                    sku_snapshot=inventory_item.product.sku,
                    product_name_snapshot=inventory_item.product.name,
                    unit_price=inventory_item.product.unit_price,
                    quantity=item.quantity,
                )
            )
            reservations.append((inventory_item, item.quantity))
        return resolved, reservations

    def _catalog_by_sku(self, cabinet_id: UUID) -> dict[str, CabinetInventory]:
        return {
            self._normalize_sku(item.sku): item
            for item in self.inventory_repository.list_by_cabinet_id(cabinet_id)
        }

    def _resolve_item(
        self,
        catalog: dict[str, CabinetInventory],
        sku: str,
        seen: set[str],
    ) -> CabinetInventory:
        normalized_sku = self._normalize_sku(sku)
        if normalized_sku in seen:
            raise BusinessValidationError(f"Duplicate cart SKU: {sku}.")
        seen.add(normalized_sku)

        inventory_item = catalog.get(normalized_sku)
        if inventory_item is None:
            raise BusinessValidationError(f"SKU is not configured for this cabinet: {sku}.")
        if not inventory_item.product.is_active:
            raise BusinessValidationError(f"Product is inactive for SKU: {sku}.")
        price = inventory_item.product.unit_price
        if price != price.to_integral_value():
            raise BusinessValidationError(f"Legacy fractional VND price for SKU {sku} requires catalog review.")
        return inventory_item

    @staticmethod
    def _ensure_stock(item: CabinetInventory, requested_quantity: int) -> None:
        if requested_quantity > item.quantity:
            raise ConflictError(
                f"Insufficient stock for SKU {item.sku}: "
                f"requested {requested_quantity}, available {item.quantity}."
            )

    @staticmethod
    def _normalize_sku(sku: str) -> str:
        return sku.strip().lower()
