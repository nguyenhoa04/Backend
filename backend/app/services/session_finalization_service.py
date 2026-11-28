"""Sequence barrier and one transaction for authoritative order/wallet/session."""
import json
import logging
import time

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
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
        from app.services.session_reset_guard import ensure_session_not_reset
        ensure_session_not_reset(self.db, session_id, lock=False)
        from app.services.settlement_receipt_service import SettlementReceiptService
        projection = SettlementReceiptService(self.db).get(session_id)
        session, record, order = projection.session, projection.final, projection.order
        if session is None or record is None:
            raise NotFoundError("Session finalization not found.")
        if cabinet_id is not None and session.cabinet_id != cabinet_id:
            raise ConflictError("Final session does not belong to the authenticated cabinet.")
        response = dict(record.response_json or self._receipt(record, session, projection=projection))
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
        # A read only advertises recovery; money is moved only by a replay of
        # the same authenticated immutable POST, never by this GET projection.
        if self._can_resume(projection):
            from app.services.terms_acceptance_service import TermsAcceptanceService
            from app.services.settlement_receipt_service import SettlementReceiptService
            try:
                SettlementReceiptService(self.db).verify_payable_order(session, record, order)
                if TermsAcceptanceService(self.db).is_current_accepted(session.user_id):
                    response["settlement_retryable"] = True
            except (BusinessValidationError, ValueError, TypeError):
                pass
        response.update(projection.fields)
        response["payment_status"] = order.payment_status.value if order else None
        response["wallet_balance"] = str(projection.wallet.balance) if projection.wallet else None
        if projection.settled:
            response.update(ack_state="COMPLETED", reason=None)
            if record.status != "COMPLETED":
                response["historical_ack_state"] = record.status
        elif (projection.review and record.status not in {"REVIEW_REQUIRED", "AWAITING_EVENTS", "RETRYABLE_FAILURE"}) or response.get("ack_state") == "COMPLETED":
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
        if settings.DEBT_SETTLEMENT_ENABLED and settings.AUTO_PAY_ON_FINALIZE:
            # Recovery of a committed order uses the same order -> session lock
            # order as manual payment. Initial finalization has no visible order.
            # This avoids a session/order deadlock against a concurrent retry.
            candidate = self.db.scalar(select(Order.id).join(SessionFinalization,
                SessionFinalization.session_id == Order.session_id).where(
                    Order.session_id == session_id,
                    Order.idempotency_key == payload.final_event_id,
                    Order.payment_status == OrderPaymentStatus.UNPAID,
                    SessionFinalization.status.in_(("PAYMENT_REQUIRED", "PAYMENT_FAILED"))))
            if candidate is not None:
                from app.repositories.order_repository import OrderRepository
                OrderRepository(self.db).get_by_id_for_update(candidate)
        from app.services.session_reset_guard import ensure_session_not_reset
        session = ensure_session_not_reset(self.db, session_id)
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
            if (record.status in {"PAYMENT_REQUIRED", "PAYMENT_FAILED"}
                    and settings.DEBT_SETTLEMENT_ENABLED and settings.AUTO_PAY_ON_FINALIZE
                    and self.db.scalar(select(Order.id).where(Order.session_id == session_id)) is not None):
                return self._resume_verified_settlement(record, session)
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
        if settings.DEBT_SETTLEMENT_ENABLED:
            from app.services.terms_acceptance_service import TermsAcceptanceService
            try:
                TermsAcceptanceService(self.db).require_current(session.user_id)
            except ConflictError:
                # Keep the immutable Pi final retryable so the user can accept
                # terms through the independent authenticated API, then retry it.
                return self._finish(record, session, "RETRYABLE_FAILURE", "terms_acceptance_required")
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
            if settings.AUTO_PAY_ON_FINALIZE and settings.DEBT_SETTLEMENT_ENABLED:
                from app.services.session_settlement_service import SessionSettlementService
                result = SessionSettlementService(self.db).settle_verified_order(order, session, record)
            elif settings.AUTO_PAY_ON_FINALIZE:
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
            if not payment_savepoint.is_active:
                self.db.rollback()
                raise
            payment_savepoint.rollback()
            return self._finish(record, session, "RETRYABLE_FAILURE", str(exc))
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Final payment transaction conflict; retry immutable final.") from exc
        except Exception:
            self.db.rollback()
            raise

    @staticmethod
    def _can_resume(projection):
        session, record, order = projection.session, projection.final, projection.order
        return (settings.DEBT_SETTLEMENT_ENABLED and settings.AUTO_PAY_ON_FINALIZE
            and record is not None and record.status in {"PAYMENT_REQUIRED", "PAYMENT_FAILED"}
            and order is not None and order.idempotency_key == record.final_event_id
            and order.status == OrderStatus.CONFIRMED and order.payment_status == OrderPaymentStatus.UNPAID
            and session.status == ShoppingSessionStatus.PENDING_CHECKOUT
            and projection.debt is None and not projection.review and not projection.settled)

    def _resume_verified_settlement(self, record, session):
        from app.services.settlement_receipt_service import SettlementReceiptService
        from app.services.session_settlement_service import SessionSettlementService
        from app.services.terms_acceptance_service import TermsAcceptanceService
        receipts = SettlementReceiptService(self.db)
        projection = receipts.get(session.id)
        if not self._can_resume(projection):
            return self._finish(record, session, "REVIEW_REQUIRED", "settlement_recovery_evidence_inconsistent")
        try:
            receipts.verify_payable_order(session, record, projection.order)
        except (BusinessValidationError, ValueError, TypeError):
            return self._finish(record, session, "REVIEW_REQUIRED", "settlement_recovery_physical_proof_invalid")
        try:
            TermsAcceptanceService(self.db).require_current(session.user_id)
        except ConflictError:
            return self._finish(record, session, record.status, "terms_acceptance_required")
        savepoint = self.db.begin_nested()
        try:
            if record.status == "PAYMENT_FAILED":
                previous = dict(record.response_json or {})
                history = list(previous.get("failure_history", []))
                failure = {"status": record.status, "reason": previous.get("reason")}
                if not history or history[-1] != failure:
                    history.append(failure)
                record.response_json = {**previous, "failure_history": history}
            record.status = "PAYMENT_REQUIRED"
            session.checkout_state = "pending_checkout"
            self.db.flush()
            SessionSettlementService(self.db).settle_verified_order(projection.order, session, record)
            savepoint.commit()
            return self._finish(record, session, "COMPLETED", None)
        except (BusinessValidationError, NotFoundError, ConflictError) as exc:
            if not savepoint.is_active:
                self.db.rollback()
                raise
            savepoint.rollback()
            return self._finish(record, session, record.status, str(exc))
        except Exception:
            self.db.rollback()
            raise

    def _receipt(self, record, session, reason=None, *, projection=None):
        from app.services.settlement_receipt_service import SettlementReceiptService
        projection = projection or SettlementReceiptService(self.db).get(session.id)
        wallet, order = projection.wallet, projection.order
        return {"ack_state": record.status, "final_event_id": record.final_event_id,
                "session_id": str(session.id), "order_id": str(order.id) if order else None,
                "payment_status": order.payment_status.value if order else None,
                "wallet_balance": str(wallet.balance) if wallet else None, "reason": reason,
                **projection.fields}

    def _finish(self, record, session, status, reason):
        record.status = status
        phase = {"COMPLETED": "completed", "REVIEW_REQUIRED": "review_required", "AWAITING_EVENTS": "awaiting_events",
                 "PAYMENT_FAILED": "payment_failed", "PAYMENT_REQUIRED": "pending_checkout",
                 "RETRYABLE_FAILURE": "finalizing"}[status]
        if session.checkout_state != phase:
            session.checkout_state = phase
            session.checkout_version += 1
        self.db.flush()  # Projection must observe all staged financial/session rows.
        response = self._receipt(record, session, reason)
        if status == "COMPLETED" and response["settlement_state"] not in {"FULLY_PAID", "SETTLED_WITH_DEBT"}:
            raise ConflictError("Completed settlement is missing valid durable evidence.")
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
