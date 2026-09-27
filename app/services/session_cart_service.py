from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.session_cart import SessionCart, SessionCartItem
from app.schemas.temp_cart_telemetry import (
    TempCartTelemetryItem,
    TempCartTelemetryRequest,
    TempCartTelemetryResponse,
)


class SessionCartService:
    """Persist the latest active cart while keeping immutable cart snapshots."""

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
            cart.items.clear()
            self.db.flush()

        cart.snapshot_version = payload.snapshot_version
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

    def get_response(self, session_id: UUID) -> TempCartTelemetryResponse | None:
        cart = self._get_model(session_id)
        if cart is None:
            return None
        return TempCartTelemetryResponse(
            session_id=cart.session_id,
            snapshot_version=cart.snapshot_version,
            total_quantity=cart.total_quantity,
            subtotal=int(cart.subtotal),
            updated_at=cart.updated_at,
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

    def _get_model(self, session_id: UUID) -> SessionCart | None:
        stmt = (
            select(SessionCart)
            .options(selectinload(SessionCart.items))
            .where(SessionCart.session_id == session_id)
        )
        return self.db.scalar(stmt)
