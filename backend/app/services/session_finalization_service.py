"""Sequence barrier and one transaction for authoritative order/wallet/session."""
import json
import logging
import time

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.order import Order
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
            if record.status != "AWAITING_EVENTS":
                response = record.response_json or self._receipt(record, session)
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
        projection = cart_service.get_response(session_id)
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
            if settings.AUTO_PAY_ON_FINALIZE:
                PaymentService(self.db).complete_wallet_payment(order.id,
                    idempotency_key=f"session-payment:{session_id}", commit=False)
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
            return self._finish(record, session, "PAYMENT_FAILED", str(exc))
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
                 "PAYMENT_FAILED": "payment_failed", "PAYMENT_REQUIRED": "pending_checkout"}[status]
        if session.checkout_state != phase:
            session.checkout_state = phase
            session.checkout_version += 1
        response = self._receipt(record, session, reason)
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
