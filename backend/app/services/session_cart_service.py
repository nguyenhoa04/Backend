from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import BusinessValidationError, NotFoundError
from app.core.config import settings
from app.models.cabinet_inventory import CabinetInventory
from app.models.device_event import DeviceEvent
from app.models.product import Product
from app.models.session_cart import SessionCart, SessionCartItem
from app.schemas.temp_cart_telemetry import (
    TempCartTelemetryItem,
    TempCartTelemetryRequest,
    TempCartTelemetryResponse,
    cart_timestamp_utc,
)


class SessionCartService:
    """Persist UI projections; derive commerce versions only from complete event groups."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def upsert_from_temp_cart(
        self,
        payload: TempCartTelemetryRequest,
        *,
        source: str = "pi",
    ) -> SessionCart | None:
        # Legacy/test sessions without configured inventory do not have product IDs.
        # Their immutable snapshots and in-memory behavior remain available.
        if any(item.product_id is None for item in payload.items):
            return None

        cart = self._get_model(payload.session_id)
        if cart is not None and cart.source == "pi_event":
            # Defense in depth for callers outside the telemetry endpoint.
            return cart
        if cart is None:
            cart = SessionCart(
                session_id=payload.session_id,
                snapshot_version=payload.snapshot_version,
                source=source,
                status="open",
            )
            self.db.add(cart)
            self.db.flush()
        else:
            if (cart.total_quantity == payload.total_quantity and
                    {item.sku_snapshot: (item.quantity, int(item.unit_price), item.unit_weight_grams) for item in cart.items} ==
                    {item.sku: (item.quantity, item.unit_price, item.unit_weight_grams) for item in payload.items if item.quantity}):
                return cart
            cart.items.clear()
            self.db.flush()

        cart.snapshot_version = payload.snapshot_version
        cart.cart_version += 1  # UI projection revision, never the SESSION_FINAL commerce version.
        cart.source = source
        cart.status = "open"
        cart.total_quantity = sum(item.quantity for item in payload.items)
        cart.subtotal = Decimal(
            sum(item.unit_price * item.quantity for item in payload.items)
        )
        cart.items.extend(
            SessionCartItem(
                product_id=item.product_id,
                sku_snapshot=item.sku,
                product_name_snapshot=item.name,
                unit_price=Decimal(item.unit_price),
                unit_weight_grams=item.unit_weight_grams,
                quantity=item.quantity,
                line_total=Decimal(item.unit_price * item.quantity),
            )
            for item in payload.items
            if item.quantity > 0
        )
        self.db.add(cart)
        self.db.flush()
        return cart

    def get_response(self, session_id: UUID, *, authoritative_only: bool = False) -> TempCartTelemetryResponse | None:
        cart = self._get_model(session_id)
        if cart is None or (authoritative_only and cart.source != "pi_event"):
            return None
        if cart.subtotal != cart.subtotal.to_integral_value() or any(
                item.unit_price != item.unit_price.to_integral_value() for item in cart.items):
            raise BusinessValidationError("Legacy fractional VND cart prices require catalog review; no amount was truncated.")
        return TempCartTelemetryResponse(
            session_id=cart.session_id,
            snapshot_version=cart.snapshot_version,
            cart_version=cart.cart_version,
            total_quantity=cart.total_quantity,
            subtotal=int(cart.subtotal),
            updated_at=cart_timestamp_utc(cart.updated_at),
            items=[
                TempCartTelemetryItem(
                    product_id=item.product_id,
                    sku=item.sku_snapshot,
                    name=item.product_name_snapshot,
                    quantity=item.quantity,
                    unit_price=int(item.unit_price),
                    unit_weight_grams=item.unit_weight_grams,
                )
                for item in cart.items
            ],
        )

    def mark_finalized(self, session_id: UUID) -> None:
        cart = self._get_model(session_id)
        if cart is not None:
            cart.status = "finalized"
            self.db.add(cart)

    def apply_confirmed_product_event(
        self,
        *,
        session_id: UUID,
        cabinet_id: UUID,
        payload: dict,
        increment_version: bool = True,
    ) -> SessionCart:
        action, product, event_id, quantity = self.validate_product_event(cabinet_id=cabinet_id, payload=payload)
        sku = product.sku

        cart = self._get_model(session_id)
        if cart is None:
            cart = SessionCart(
                session_id=session_id,
                snapshot_version=f"event:{event_id}",
                source="pi_event",
                status="open",
            )
            self.db.add(cart)
            self.db.flush()

        if cart.source != "pi_event":
            # The first authoritative interaction replaces the fallback projection.
            # Its quantities/prices are never a starting point for commerce truth.
            cart.items.clear()
            self.db.flush()

        item = next((item for item in cart.items if item.sku_snapshot == sku), None)
        if action == "PICKUP":
            if item is None:
                item = SessionCartItem(
                    product_id=product.id,
                    sku_snapshot=product.sku,
                    product_name_snapshot=product.name,
                    unit_price=product.unit_price,
                    unit_weight_grams=product.unit_weight_grams,
                    quantity=0,
                    line_total=Decimal("0.00"),
                )
                cart.items.append(item)
            item.quantity += quantity
            item.line_total = item.unit_price * item.quantity
        elif item is not None and item.quantity >= quantity:
            item.quantity -= quantity
            if item.quantity <= 0:
                cart.items.remove(item)
            else:
                item.line_total = item.unit_price * item.quantity
        else:
            raise BusinessValidationError("Return quantity exceeds the current cart quantity.")

        cart.snapshot_version = f"event:{event_id}"
        if increment_version:
            cart.cart_version += 1
        cart.source = "pi_event"
        cart.total_quantity = sum(item.quantity for item in cart.items)
        cart.subtotal = sum(
            (item.unit_price * item.quantity for item in cart.items), Decimal("0.00"),
        )
        self.db.add(cart)
        self.db.flush()
        return cart

    @staticmethod
    def authoritative_interaction_version(events: list[DeviceEvent]) -> tuple[int, bool]:
        """Count committed CONFIRMED groups once; incomplete bundles count zero.

        The event writer commits a bundle's cart mutation with its last child.
        Callers read under the same session transaction lock as that writer.
        The bool tells finalization to wait for remaining bundle children, even
        when the submitted sequence list only includes the first child.
        """
        identities: set[str] = set()
        groups: dict[str, list[dict]] = {}
        for event in events:
            body = event.payload_json or {}
            if body.get("status") != "CONFIRMED" or body.get("event_id") != event.event_id:
                raise BusinessValidationError("Authoritative version requires immutable CONFIRMED events.")
            group = body.get("interaction_group_id")
            if group:
                groups.setdefault(group, []).append(body)
            else:
                identities.add(event.event_id)
        complete = True
        for group, children in groups.items():
            items = (children[0].get("evidence") or {}).get("bundle_items")
            if not isinstance(items, dict) or not items:
                raise BusinessValidationError("Authoritative group requires its complete bundle map.")
            if (len(children) != len(items) or set(items) != {child.get("sku_id") for child in children}
                    or any((child.get("evidence") or {}).get("bundle_items") != items
                           or child.get("quantity", 1) != items.get(child.get("sku_id")) for child in children)):
                complete = False
                continue
            identities.add(group)
        return len(identities), complete

    def validate_product_event(self, *, cabinet_id: UUID, payload: dict) -> tuple[str, Product, str, int]:
        """Validate a child before persisting it, without partially changing the cart."""
        if payload.get("status") != "CONFIRMED":
            raise BusinessValidationError("Only CONFIRMED product events may mutate a cart.")
        action = str(payload.get("action", "")).upper()
        if action not in {"PICKUP", "RETURN"}:
            raise BusinessValidationError("Product event action must be PICKUP or RETURN.")
        sku = str(payload.get("sku_id") or "").strip().lower()
        if not sku:
            raise BusinessValidationError("Confirmed product event requires sku_id.")
        event_id = str(payload.get("event_id") or "").strip()
        if not event_id:
            raise BusinessValidationError("Confirmed product event requires event_id.")
        quantity = self.validate_quantity(payload)

        product = self.db.scalar(select(Product).where(Product.sku == sku))
        if product is None or not product.is_active:
            raise NotFoundError(f"Active product not found for SKU: {sku}.")
        if action == "PICKUP" and product.unit_price != product.unit_price.to_integral_value():
            raise BusinessValidationError(f"Legacy fractional VND price for SKU {sku} requires catalog review.")
        inventory = self.db.scalar(
            select(CabinetInventory).where(
                CabinetInventory.cabinet_id == cabinet_id,
                CabinetInventory.product_id == product.id,
            )
        )
        if inventory is None:
            raise BusinessValidationError(f"SKU is not configured for this cabinet: {sku}.")

        return action, product, event_id, quantity

    @staticmethod
    def validate_quantity(payload: dict) -> int:
        quantity = payload.get("quantity", 1)
        if type(quantity) is not int or not 1 <= quantity <= settings.MAX_INTERACTION_BUNDLE_ITEMS:
            raise BusinessValidationError(
                f"Product event quantity must be an integer between 1 and {settings.MAX_INTERACTION_BUNDLE_ITEMS}."
            )
        return quantity

    def _get_model(self, session_id: UUID) -> SessionCart | None:
        stmt = (
            select(SessionCart)
            .options(selectinload(SessionCart.items))
            .where(SessionCart.session_id == session_id)
        )
        return self.db.scalar(stmt)
