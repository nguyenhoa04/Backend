from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.order_item import OrderItem
from app.models.shopping_session import ShoppingSessionStatus
from app.repositories.order_repository import OrderRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.user_repository import UserRepository
from app.schemas.order import OrderCreateFromCartRequest
from app.services.state_machine import ensure_session_can_create_order, transition_session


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
    ) -> Order:
        if not payload.items:
            raise BusinessValidationError("Cart items must not be empty.")

        session = self.session_repository.get_by_id(payload.session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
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

        existing_order = self.order_repository.get_by_session_id(session.id)
        if existing_order:
            raise ConflictError("An order already exists for this shopping session.")

        subtotal = sum(item.unit_price * item.quantity for item in payload.items)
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
            for item in payload.items
        ]

        transition_session(session, ShoppingSessionStatus.PENDING_CHECKOUT)
        session.total_amount = final_amount

        try:
            self.order_repository.create(order)
            self.db.add_all(order_items)
            self.session_repository.update(session)
            self.db.commit()
            self.db.refresh(order)
        except IntegrityError as exc:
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
