from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.order_item import OrderItem
from app.models.inventory_movement import InventoryMovement
from app.models.cabinet_inventory import CabinetInventory
from app.models.shopping_session import ShoppingSessionStatus
from app.repositories.order_repository import OrderRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository
from app.schemas.order import OrderCreateFromCartRequest
from app.services.cart_inventory_service import CartInventoryService
from app.services.state_machine import ensure_session_can_create_order, transition_session
from app.services.transaction_lock import lock_row


class OrderService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.order_repository = OrderRepository(db)
        self.session_repository = SessionRepository(db)
        self.user_repository = UserRepository(db)

    def create_order_from_cart(
        self,
        payload: OrderCreateFromCartRequest,
        *,
        idempotency_key: str | None = None,
        commit: bool = True,
        preserve_unit_prices: bool = False,
    ) -> Order:
        if not payload.items:
            raise BusinessValidationError("Cart items must not be empty.")

        from app.services.session_reset_guard import ensure_session_not_reset
        session = ensure_session_not_reset(self.db, payload.session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        if session.checkout_version and commit:
            raise ConflictError("Ordered checkout orders must be created inside the SESSION_FINAL transaction.")
        ensure_session_can_create_order(session)

        user = self.user_repository.get_by_id(session.user_id)
        if not user:
            raise NotFoundError("User not found.")

        if idempotency_key:
            existing_idempotent_order = self.order_repository.get_by_idempotency_key(idempotency_key)
            if existing_idempotent_order:
                if existing_idempotent_order.session_id != session.id:
                    raise ConflictError("Idempotency key is already used for a different shopping session.")
                return existing_idempotent_order

        if settings.DEBT_SETTLEMENT_ENABLED:
            from app.services.terms_acceptance_service import TermsAcceptanceService
            TermsAcceptanceService(self.db).require_current(user.id)

        existing_order = self.order_repository.get_by_session_id(session.id)
        if existing_order:
            raise ConflictError("An order already exists for this shopping session.")

        resolved_items, inventory_reservations = CartInventoryService(self.db).resolve_order_items(
            session.cabinet_id,
            payload.items,
        )
        if settings.DEBT_SETTLEMENT_ENABLED and not commit:
            # Different sessions can sell the same cabinet stock concurrently.
            # Lock in deterministic order and recheck after waiting for writers.
            locked = []
            for item, quantity in sorted(inventory_reservations, key=lambda pair: str(pair[0].id)):
                item = lock_row(self.db, CabinetInventory, item.id)
                if item is None or item.quantity < quantity:
                    raise ConflictError("Insufficient cabinet stock after concurrent checkout.")
                locked.append((item, quantity))
            inventory_reservations = locked
        if preserve_unit_prices:
            authoritative = {item.sku_snapshot: item.unit_price for item in payload.items}
            resolved_items = [item.model_copy(update={"unit_price": authoritative[item.sku_snapshot]}) for item in resolved_items]

        subtotal = sum(item.unit_price * item.quantity for item in resolved_items)
        subtotal = Decimal(subtotal)
        if payload.discount_amount > subtotal:
            raise BusinessValidationError("Discount amount cannot exceed subtotal amount.")
        final_amount = subtotal - payload.discount_amount

        order = Order(
            order_code=f"ORD-{uuid4().hex[:12].upper()}",
            idempotency_key=idempotency_key,
            session_id=session.id,
            user_id=session.user_id,
            status=OrderStatus.CONFIRMED,
            payment_status=OrderPaymentStatus.UNPAID,
            subtotal_amount=subtotal,
            discount_amount=payload.discount_amount,
            final_amount=final_amount,
            currency=settings.DEFAULT_CURRENCY,
            note=payload.note,
        )
        order_items = [
            OrderItem(
                order=order,
                product_id=item.product_id,
                sku_snapshot=item.sku_snapshot,
                product_name_snapshot=item.product_name_snapshot,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.unit_price * item.quantity,
            )
            for item in resolved_items
        ]

        transition_session(session, ShoppingSessionStatus.PENDING_CHECKOUT)
        session.total_amount = final_amount

        try:
            self.order_repository.create(order)
            self.db.add_all(order_items)
            inventory_movements: list[InventoryMovement] = []
            for inventory_item, quantity in inventory_reservations:
                quantity_before = inventory_item.quantity
                inventory_item.quantity -= quantity
                self.db.add(inventory_item)
                inventory_movements.append(
                    InventoryMovement(
                        cabinet_id=session.cabinet_id,
                        cabinet_inventory_id=inventory_item.id,
                        product_id=inventory_item.product_id,
                        session_id=session.id,
                        order_id=order.id,
                        actor_user_id=session.user_id,
                        movement_type="sale",
                        quantity_delta=-quantity,
                        quantity_before=quantity_before,
                        quantity_after=inventory_item.quantity,
                        reference_code=order.order_code,
                        reason="Order finalized from shopping session.",
                    )
                )
            self.db.add_all(inventory_movements)
            self.session_repository.update(session)
            if commit:
                self.db.commit()
            else:
                self.db.flush()
            self.db.refresh(order)
        except IntegrityError as exc:
            if not commit:
                raise
            self.db.rollback()
            raise ConflictError("Failed to create order due to a database conflict.") from exc
        return order

    def get_order_by_id(self, order_id: UUID) -> Order:
        order = self.order_repository.get_by_id(order_id)
        if not order:
            raise NotFoundError("Order not found.")
        return order

    def get_order_by_session_id(self, session_id: UUID) -> Order:
        order = self.order_repository.get_by_session_id(session_id)
        if not order:
            raise NotFoundError("Order not found for this shopping session.")
        return order

    def list_orders(self, *, offset: int = 0, limit: int = 100) -> tuple[list[Order], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        orders = self.order_repository.list_all(offset=offset, limit=limit)
        return orders, len(orders)

    def list_orders_for_user(self, user_id: UUID, *, offset: int = 0, limit: int = 100) -> tuple[list[Order], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        orders = self.order_repository.list_by_user_id(user_id, offset=offset, limit=limit)
        return orders, len(orders)
