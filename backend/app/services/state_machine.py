from datetime import datetime, timezone
from uuid import UUID

from app.core.exceptions import InvalidStateTransitionError
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus


def _state_value(state: object) -> object:
    return getattr(state, "value", state)


def _entity_id(entity: object) -> UUID | None:
    return getattr(entity, "id", None)


def _raise_invalid(
    *,
    entity_type: str,
    entity_id: object | None,
    current_state: object,
    target_state: object,
    reason: str,
) -> None:
    raise InvalidStateTransitionError(
        entity_type=entity_type,
        entity_id=entity_id,
        current_state=_state_value(current_state),
        target_state=_state_value(target_state),
        reason=reason,
    )


QR_ALLOWED_TRANSITIONS: dict[QrAccessTokenStatus, set[QrAccessTokenStatus]] = {
    QrAccessTokenStatus.VALID: {
        QrAccessTokenStatus.USED,
        QrAccessTokenStatus.EXPIRED,
        QrAccessTokenStatus.REVOKED,
    },
    QrAccessTokenStatus.USED: set(),
    QrAccessTokenStatus.EXPIRED: set(),
    QrAccessTokenStatus.REVOKED: set(),
}


SESSION_ALLOWED_TRANSITIONS: dict[ShoppingSessionStatus, set[ShoppingSessionStatus]] = {
    ShoppingSessionStatus.CREATED: {
        ShoppingSessionStatus.AUTHORIZED,
        ShoppingSessionStatus.CANCELLED,
        ShoppingSessionStatus.FAILED,
    },
    ShoppingSessionStatus.AUTHORIZED: {
        ShoppingSessionStatus.UNLOCKED,
        ShoppingSessionStatus.SHOPPING,
        ShoppingSessionStatus.PENDING_CHECKOUT,
        ShoppingSessionStatus.CANCELLED,
        ShoppingSessionStatus.FAILED,
    },
    ShoppingSessionStatus.UNLOCKED: {
        ShoppingSessionStatus.SHOPPING,
        ShoppingSessionStatus.PENDING_CHECKOUT,
        ShoppingSessionStatus.CANCELLED,
        ShoppingSessionStatus.FAILED,
    },
    ShoppingSessionStatus.SHOPPING: {
        ShoppingSessionStatus.PENDING_CHECKOUT,
        ShoppingSessionStatus.CANCELLED,
        ShoppingSessionStatus.FAILED,
    },
    ShoppingSessionStatus.PENDING_CHECKOUT: {
        ShoppingSessionStatus.COMPLETED,
        ShoppingSessionStatus.CANCELLED,
        ShoppingSessionStatus.FAILED,
    },
    ShoppingSessionStatus.COMPLETED: set(),
    ShoppingSessionStatus.CANCELLED: set(),
    ShoppingSessionStatus.FAILED: set(),
    ShoppingSessionStatus.RESET_PENDING: {ShoppingSessionStatus.CANCELLED},
}

# Reset is a fenced administrative cancellation, never a payment completion.
for _source in tuple(SESSION_ALLOWED_TRANSITIONS):
    if _source != ShoppingSessionStatus.RESET_PENDING:
        SESSION_ALLOWED_TRANSITIONS[_source].add(ShoppingSessionStatus.RESET_PENDING)
SESSION_ALLOWED_TRANSITIONS[ShoppingSessionStatus.ACTIVE] = {
    ShoppingSessionStatus.RESET_PENDING,
}


ORDER_ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.DRAFT: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.COMPLETED, OrderStatus.CANCELLED},
    OrderStatus.COMPLETED: {OrderStatus.CANCELLED},
    OrderStatus.CANCELLED: set(),
}


PAYMENT_ALLOWED_TRANSITIONS: dict[OrderPaymentStatus, set[OrderPaymentStatus]] = {
    OrderPaymentStatus.UNPAID: {OrderPaymentStatus.PARTIALLY_PAID, OrderPaymentStatus.PAID, OrderPaymentStatus.FAILED},
    OrderPaymentStatus.FAILED: {OrderPaymentStatus.PARTIALLY_PAID, OrderPaymentStatus.PAID},
    OrderPaymentStatus.PARTIALLY_PAID: {OrderPaymentStatus.PAID},
    OrderPaymentStatus.PAID: {OrderPaymentStatus.REFUNDED},
    OrderPaymentStatus.REFUNDED: set(),
}


def transition_qr_token(
    qr_token: QrAccessToken,
    target: QrAccessTokenStatus,
    *,
    reason: str | None = None,
) -> QrAccessToken:
    current = qr_token.status
    if current == target:
        return qr_token
    if target not in QR_ALLOWED_TRANSITIONS[current]:
        _raise_invalid(
            entity_type="qr_access_token",
            entity_id=_entity_id(qr_token),
            current_state=current,
            target_state=target,
            reason=reason or f"QR token cannot transition from {current.value} to {target.value}.",
        )
    qr_token.status = target
    return qr_token


def expire_qr_token(qr_token: QrAccessToken) -> QrAccessToken:
    return transition_qr_token(
        qr_token,
        QrAccessTokenStatus.EXPIRED,
        reason="Only valid QR tokens can expire.",
    )


def consume_qr_token(qr_token: QrAccessToken) -> QrAccessToken:
    transition_qr_token(
        qr_token,
        QrAccessTokenStatus.USED,
        reason="Only valid QR tokens can be consumed.",
    )
    qr_token.used_at = datetime.now(timezone.utc)
    return qr_token


def transition_session(
    session: ShoppingSession,
    target: ShoppingSessionStatus,
    *,
    reason: str | None = None,
) -> ShoppingSession:
    current = session.status
    if current == target:
        return session
    if target not in SESSION_ALLOWED_TRANSITIONS[current]:
        _raise_invalid(
            entity_type="shopping_session",
            entity_id=_entity_id(session),
            current_state=current,
            target_state=target,
            reason=reason or f"Shopping session cannot transition from {current.value} to {target.value}.",
        )
    session.status = target
    return session


def complete_session(session: ShoppingSession) -> ShoppingSession:
    transition_session(
        session,
        ShoppingSessionStatus.COMPLETED,
        reason="Shopping session can complete only from pending checkout after a valid payment flow.",
    )
    session.completed_at = datetime.now(timezone.utc)
    return session


def ensure_session_can_finalize(session: ShoppingSession) -> None:
    if session.status != ShoppingSessionStatus.PENDING_CHECKOUT:
        _raise_invalid(
            entity_type="shopping_session",
            entity_id=_entity_id(session),
            current_state=session.status,
            target_state=ShoppingSessionStatus.PENDING_CHECKOUT,
            reason="Shopping session is not ready for cart finalization.",
        )


def ensure_session_can_create_order(session: ShoppingSession) -> None:
    allowed = {
        ShoppingSessionStatus.AUTHORIZED,
        ShoppingSessionStatus.UNLOCKED,
        ShoppingSessionStatus.SHOPPING,
        ShoppingSessionStatus.PENDING_CHECKOUT,
    }
    if session.status not in allowed:
        _raise_invalid(
            entity_type="shopping_session",
            entity_id=_entity_id(session),
            current_state=session.status,
            target_state=ShoppingSessionStatus.PENDING_CHECKOUT,
            reason="Shopping session is not in a valid state for order creation.",
        )


def transition_order(order: Order, target: OrderStatus, *, reason: str | None = None) -> Order:
    current = order.status
    if current == target:
        return order
    if target not in ORDER_ALLOWED_TRANSITIONS[current]:
        _raise_invalid(
            entity_type="order",
            entity_id=_entity_id(order),
            current_state=current,
            target_state=target,
            reason=reason or f"Order cannot transition from {current.value} to {target.value}.",
        )
    order.status = target
    return order


def complete_order(order: Order) -> Order:
    return transition_order(
        order,
        OrderStatus.COMPLETED,
        reason="Only confirmed orders can be completed.",
    )


def cancel_order(order: Order, *, reason: str | None = None) -> Order:
    return transition_order(
        order,
        OrderStatus.CANCELLED,
        reason=reason or "Order cannot be cancelled from its current state.",
    )


def transition_order_payment(
    order: Order,
    target: OrderPaymentStatus,
    *,
    reason: str | None = None,
) -> Order:
    current = order.payment_status
    if current == target:
        return order
    if target not in PAYMENT_ALLOWED_TRANSITIONS[current]:
        _raise_invalid(
            entity_type="order_payment",
            entity_id=_entity_id(order),
            current_state=current,
            target_state=target,
            reason=reason or f"Order payment cannot transition from {current.value} to {target.value}.",
        )
    order.payment_status = target
    return order


def mark_payment_failed(order: Order) -> Order:
    return transition_order_payment(
        order,
        OrderPaymentStatus.FAILED,
        reason="Only unpaid orders can be marked payment failed.",
    )


def capture_payment(order: Order) -> Order:
    transition_order_payment(
        order,
        OrderPaymentStatus.PAID,
        reason="Only unpaid orders can be paid.",
    )
    complete_order(order)
    return order


def refund_payment(order: Order) -> Order:
    transition_order_payment(
        order,
        OrderPaymentStatus.REFUNDED,
        reason="Only paid orders can be refunded.",
    )
    cancel_order(order, reason="Refunded orders are cancelled in the current order model.")
    order.refunded_amount = order.final_amount
    return order
