"""Sequence barrier and one transaction for authoritative order/wallet/session."""
import json
import logging
import time

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.order import Order, OrderPaymentStatus
from app.models.wallet_transaction import WalletTransaction, WalletTransactionDirection, WalletTransactionStatus, WalletTransactionType
from app.repositories.wallet_transaction_repository import WalletTransactionRepository
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.repositories.wallet_repository import WalletRepository
from app.schemas.order import OrderCreateFromCartRequest, OrderItemInput
from app.services.order_service import OrderService
from app.services.payment_service import PaymentService
from app.services.session_cart_service import SessionCartService
from app.services.state_machine import complete_session
from app.services.session_cart_realtime import BACKEND_CLOCK_ID

logger = logging.getLogger(__name__)


class SessionFinalizationService:
    def __init__(self, db):
        self.db = db
        self.trace = {}

    def current_ack(self, session_id, *, cabinet_id=None):
        """Project settlement without overwriting the immutable evidence/receipt."""
        session = self.db.get(ShoppingSession, session_id)
        record = self.db.get(SessionFinalization, session_id)
        if session is None or record is None:
            raise NotFoundError("Session finalization not found.")
        if cabinet_id is not None and session.cabinet_id != cabinet_id:
            raise ConflictError("Final session does not belong to the authenticated cabinet.")
        response = dict(record.response_json or self._receipt(record, session))
        order = self.db.scalar(select(Order).where(Order.session_id == session_id))
        if record.status == "PAYMENT_FAILED" and order is None:
            # Old versions sealed pre-order processing errors as payment failures.
            # Recover only an actual pre-order failure; orphan settlement evidence
            # requires review and must never create another chargeable order.
            debit = self.db.scalar(select(WalletTransaction.id).where(
                WalletTransaction.session_id == session_id,
                WalletTransaction.transaction_type.in_((WalletTransactionType.PURCHASE, WalletTransactionType.DEBIT)),
            ).limit(1))
            if (session.status in {ShoppingSessionStatus.SHOPPING, ShoppingSessionStatus.PENDING_CHECKOUT}
                    and response.get("order_id") is None and debit is None):
                response.update(ack_state="RETRYABLE_FAILURE", historical_ack_state=record.status)
            else:
                response.update(ack_state="REVIEW_REQUIRED", reason="orphan_settlement_requires_review")
        settled = False
        if record.status not in {"REVIEW_REQUIRED", "AWAITING_EVENTS", "RETRYABLE_FAILURE"} and order:
            transactions = WalletTransactionRepository(self.db)
            purchase = transactions.get_purchase_by_order_id(order.id)
            paid_or_settled = order.payment_status == OrderPaymentStatus.PAID
            if order.payment_status == OrderPaymentStatus.REFUNDED:
                refund = transactions.get_by_order_and_type(order.id, WalletTransactionType.REFUND)
                paid_or_settled = bool(refund and purchase
                    and refund.status == WalletTransactionStatus.COMPLETED
                    and refund.direction == WalletTransactionDirection.CREDIT
                    and refund.amount == order.final_amount and refund.user_id == order.user_id
                    and refund.wallet_id == purchase.wallet_id)
            if (session.status == ShoppingSessionStatus.COMPLETED
                    and paid_or_settled and purchase
                    and purchase.status == WalletTransactionStatus.COMPLETED
                    and purchase.direction == WalletTransactionDirection.DEBIT
                    and purchase.amount == order.final_amount and purchase.user_id == order.user_id):
                settled = True
                response.update(ack_state="COMPLETED", payment_status=order.payment_status.value, reason=None)
                if record.status != "COMPLETED":
                    response["historical_ack_state"] = record.status
                wallet = WalletRepository(self.db).get_by_user_id(session.user_id)
                response["wallet_balance"] = str(wallet.balance) if wallet else None
        if not order and record.status == "COMPLETED" and session.status == ShoppingSessionStatus.COMPLETED:
            from app.models.session_cart import SessionCart
            cart = self.db.scalar(select(SessionCart).where(SessionCart.session_id == session_id))
            settled = (not (record.payload_json or {}).get("final_items")
                and (cart is None or (cart.total_quantity == 0 and cart.subtotal == 0)))
        if response.get("ack_state") == "COMPLETED" and not settled:
            response.update(ack_state="REVIEW_REQUIRED", reason="settlement_evidence_inconsistent")
        return response

    def process(self, session_id, payload, *, cabinet_id=None, _retry=False):
        body = payload.model_dump(mode="json")
        if payload.session_id != session_id:
            raise ConflictError("Final session identity does not match endpoint.")
        self.trace = {**payload.trace, "session_id": str(session_id), "final_event_id": payload.final_event_id,
            "backend_clock_id": BACKEND_CLOCK_ID,
            "backend_final_received_at_unix_ms": time.time() * 1000,
            "backend_final_received_at_monotonic_ms": time.monotonic() * 1000}
        session = self.db.scalar(select(ShoppingSession).where(ShoppingSession.id == session_id).with_for_update())
        if session is None:
            raise NotFoundError("Shopping session not found.")
        if cabinet_id is not None and session.cabinet_id != cabinet_id:
            raise ConflictError("Final session does not belong to the authenticated cabinet.")
        record = self.db.scalar(select(SessionFinalization).where(SessionFinalization.session_id == session_id).with_for_update())
        if record is None:
            record = SessionFinalization(session_id=session_id, final_event_id=payload.final_event_id,
                                         status="AWAITING_EVENTS", payload_json=body)
            self.db.add(record)
            try:
                self.db.flush()  # Unique session/final key reserves SQLite writer before checking cart/wallet.
            except IntegrityError:
                self.db.rollback()
                if _retry:
                    raise ConflictError("Concurrent finalization reservation conflict.")
                return self.process(session_id, payload, cabinet_id=cabinet_id, _retry=True)
        else:
            # SQLite has no FOR UPDATE: a harmless UPDATE obtains its writer
            # lock, then refreshes any record read before another final committed.
            self.db.execute(update(SessionFinalization).where(SessionFinalization.session_id == session_id)
                            .values(status=SessionFinalization.status))
            self.db.refresh(record)
            self.db.refresh(session)
            if record.payload_json != body or record.final_event_id != payload.final_event_id:
                raise ConflictError("Immutable SESSION_FINAL was retried with conflicting evidence.")
            old_failure_without_order = (record.status == "PAYMENT_FAILED"
                and self.current_ack(session_id, cabinet_id=cabinet_id).get("ack_state") == "RETRYABLE_FAILURE")
            if old_failure_without_order:
                historical = dict(record.response_json or {})
                history = list(historical.get("failure_history", []))
                failure = {"status": record.status, "reason": historical.get("reason")}
                if not history or history[-1] != failure:
                    history.append(failure)
                record.response_json = {**historical, "failure_history": history}
            if record.status not in {"AWAITING_EVENTS", "RETRYABLE_FAILURE"} and not old_failure_without_order:
                response = self.current_ack(session_id, cabinet_id=cabinet_id)
                self.db.rollback()  # Release read/writer locks on idempotent ACK.
                return response
        if session.status not in {ShoppingSessionStatus.SHOPPING, ShoppingSessionStatus.PENDING_CHECKOUT}:
            raise ConflictError("Session is not in a finalizable state.")
        if payload.final_status == "REVIEW_REQUIRED":
            return self._finish(record, session, "REVIEW_REQUIRED", "physical_evidence_requires_review")
        close = self.db.scalar(select(DeviceEvent).where(DeviceEvent.session_id == session_id,
            DeviceEvent.event_type == DeviceEventType.CHECKOUT_STARTED).order_by(DeviceEvent.created_at.desc()))
        if (close is None or not (close.payload_json or {}).get("lock_confirmed")
                or (close.payload_json or {}).get("door_closed_at_unix_ms") != payload.door_closed_at_unix_ms
                or session.status != ShoppingSessionStatus.PENDING_CHECKOUT):
            return self._finish(record, session, "REVIEW_REQUIRED", "missing_physical_close_or_lock_proof")
        events = list(self.db.scalars(select(DeviceEvent).where(DeviceEvent.session_id == session_id,
            DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION).order_by(DeviceEvent.interaction_sequence)))
        received = {event.interaction_sequence: event.event_id for event in events if event.interaction_sequence is not None}
        required = list(range(1, payload.last_interaction_sequence + 1))
        if any(sequence not in received for sequence in required):
            return self._finish(record, session, "AWAITING_EVENTS", "missing_interaction_sequence")
        if (len(events) != len(required) or list(received) != required
                or [received[sequence] for sequence in required] != payload.interaction_event_ids):
            return self._finish(record, session, "REVIEW_REQUIRED", "interaction_stream_conflict")
        cart_service = SessionCartService(self.db)
        try:
            authoritative_version, groups_complete = cart_service.authoritative_interaction_version(events)
        except BusinessValidationError:
            return self._finish(record, session, "REVIEW_REQUIRED", "interaction_stream_conflict")
        try:
            projection = cart_service.get_response(session_id)
        except BusinessValidationError as exc:
            return self._finish(record, session, "RETRYABLE_FAILURE", str(exc))
        logger.info("SESSION_FINAL_CART_VERSION session=%s pi_authoritative=%s backend_authoritative=%s "
                    "projection=%s groups_complete=%s", session_id, payload.cart_version,
                    authoritative_version, projection.cart_version if projection else 0, groups_complete)
        if not groups_complete:
            return self._finish(record, session, "AWAITING_EVENTS", "missing_interaction_group")
        cart = cart_service.get_response(session_id, authoritative_only=True)
        actual_items = {item.sku: item.quantity for item in cart.items} if cart else {}
        if payload.cart_version != authoritative_version:
            return self._finish(record, session, "REVIEW_REQUIRED", "cart_version_conflict")
        if {item.sku: item.quantity for item in payload.final_items} != actual_items:
            return self._finish(record, session, "REVIEW_REQUIRED", "authoritative_cart_conflict")
        if self.db.scalar(select(DeviceEvent.id).where(DeviceEvent.session_id == session_id,
                DeviceEvent.event_type == DeviceEventType.DOOR_CLOSED,
                DeviceEvent.payload_json["uncertain_events"].as_integer() > 0).limit(1)):
            return self._finish(record, session, "REVIEW_REQUIRED", "unresolved_physical_events")
        if self.db.scalar(select(Order).where(Order.session_id == session_id)) is not None:
            return self._finish(record, session, "REVIEW_REQUIRED", "existing_order_from_another_finalization")
        payment_savepoint = self.db.begin_nested()
        try:
            if not actual_items:
                session.total_amount = 0
                complete_session(session)
                payment_savepoint.commit()
                return self._finish(record, session, "COMPLETED", None)
            # Items/prices originate only from Backend's CONFIRMED-event cart.
            order = OrderService(self.db).create_order_from_cart(OrderCreateFromCartRequest(
                session_id=session_id, items=[OrderItemInput(product_id=item.product_id,
                    sku_snapshot=item.sku, product_name_snapshot=item.name,
                    unit_price=item.unit_price, quantity=item.quantity) for item in cart.items]),
                idempotency_key=payload.final_event_id, commit=False, preserve_unit_prices=True)
            # Reconciliation and every sequence/cart/lock assertion above have
            # succeeded. Persist the payable phase in this same transaction;
            # PaymentService still enforces its review and lifecycle guards.
            record.status = "PAYMENT_REQUIRED"
            if session.checkout_state != "pending_checkout":
                session.checkout_state = "pending_checkout"
                session.checkout_version += 1
            self.db.flush()
            if settings.AUTO_PAY_ON_FINALIZE:
                try:
                    PaymentService(self.db).complete_wallet_payment(order.id,
                        idempotency_key=f"session-payment:{session_id}", commit=False)
                except (BusinessValidationError, NotFoundError, ConflictError):
                    # PaymentService records expected pre-debit failures. Keep
                    # the reconciled order, inventory sale and failure attempt.
                    # Unexpected failures still roll back the savepoint below.
                    from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
                    attempt = self.db.scalar(select(PaymentAttempt).where(
                        PaymentAttempt.idempotency_key == f"session-payment:{session_id}"))
                    if attempt is None or attempt.status != PaymentAttemptStatus.FAILED:
                        raise
                    cart_service.mark_finalized(session_id)
                    payment_savepoint.commit()
                    return self._finish(record, session, "PAYMENT_FAILED", attempt.failure_message)
                result = "COMPLETED"
            else:
                result = "PAYMENT_REQUIRED"
            cart_service.mark_finalized(session_id)
            payment_savepoint.commit()
            return self._finish(record, session, result, None)
        except (BusinessValidationError, NotFoundError, ConflictError) as exc:
            # Roll back financial work while retaining the outer final/session
            # reservation. A concurrent retry cannot pay between rollback and
            # the durable nonpayable failure ACK.
            payment_savepoint.rollback()
            return self._finish(record, session, "RETRYABLE_FAILURE", str(exc))
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Final payment transaction conflict; retry immutable final.") from exc
        except Exception:
            self.db.rollback()
            raise

    def _receipt(self, record, session, reason=None):
        wallet = WalletRepository(self.db).get_by_user_id(session.user_id)
        order = self.db.scalar(select(Order).where(Order.session_id == session.id))
        return {"ack_state": record.status, "final_event_id": record.final_event_id,
                "session_id": str(session.id), "order_id": str(order.id) if order else None,
                "payment_status": order.payment_status.value if order else None,
                "wallet_balance": str(wallet.balance) if wallet else None, "reason": reason}

    def _finish(self, record, session, status, reason):
        record.status = status
        phase = {"COMPLETED": "completed", "REVIEW_REQUIRED": "review_required", "AWAITING_EVENTS": "awaiting_events",
                 "PAYMENT_FAILED": "payment_failed", "PAYMENT_REQUIRED": "pending_checkout",
                 "RETRYABLE_FAILURE": "finalizing"}[status]
        if session.checkout_state != phase:
            session.checkout_state = phase
            session.checkout_version += 1
        response = self._receipt(record, session, reason)
        history = list((record.response_json or {}).get("failure_history", []))
        if status == "RETRYABLE_FAILURE":
            failure = {"status": status, "reason": reason}
            if not history or history[-1] != failure:
                history.append(failure)
        if history:
            response["failure_history"] = history
        record.response_json = response
        self.db.add_all([record, session])
        self.db.commit()  # The sole order + inventory + wallet + payment + session commit.
        if status == "COMPLETED":
            self.trace["backend_payment_committed_at_unix_ms"] = time.time() * 1000
            self.trace["backend_payment_committed_at_monotonic_ms"] = time.monotonic() * 1000
        logger.info("SESSION_FINAL_ACK session=%s final_event=%s state=%s reason=%s",
                    session.id, record.final_event_id, status, reason)
        logger.info("CHECKOUT_RECORD %s", json.dumps(self.trace, sort_keys=True))
        return response
