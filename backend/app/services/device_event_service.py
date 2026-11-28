from datetime import datetime, timezone
import time
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.config import settings
from app.models.cabinet import CabinetStatus
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.device_event_repository import DeviceEventRepository
from app.repositories.session_repository import SessionRepository
from app.schemas.device_event import DeviceEventCreate
from app.services.state_machine import transition_session
from app.services.session_cart_service import SessionCartService


class DeviceEventService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.device_event_repository = DeviceEventRepository(db)
        self.session_repository = SessionRepository(db)
        self.product_cart_ready = True
        self.duplicate = False
        self.cart_committed_at_unix_ms = None
        self.cart_committed_at_monotonic_ms = None

    def create_device_event(self, payload: DeviceEventCreate) -> DeviceEvent:
        if payload.session_id:
            from app.services.session_reset_guard import ensure_session_not_reset
            ensure_session_not_reset(self.db, payload.session_id)
        cabinet = self.cabinet_repository.get_by_id(payload.cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not active.")

        commerce_id = None
        interaction_sequence = None
        if payload.event_type == DeviceEventType.PRODUCT_INTERACTION:
            interaction_sequence = (payload.payload_json or {}).get("interaction_sequence")
            if interaction_sequence is not None and (type(interaction_sequence) is not int or interaction_sequence < 1):
                raise BusinessValidationError("interaction_sequence must be a positive integer.")
            commerce_id = (payload.payload_json or {}).get("event_id")
            if not isinstance(commerce_id, str) or not commerce_id.strip() or len(commerce_id) > 255:
                raise BusinessValidationError("Product interaction requires a bounded stable event_id.")
            existing = self.db.scalar(select(DeviceEvent).where(DeviceEvent.event_id == commerce_id))
            if existing is not None:
                return self._duplicate_ack(existing, payload)
        if payload.correlation_id:
            existing = self.device_event_repository.get_by_correlation_id(payload.cabinet_id, payload.correlation_id)
            if existing is not None:
                return self._duplicate_ack(existing, payload)

        session = None
        if payload.session_id:
            # Use the same lock order as SESSION_FINAL on PostgreSQL. Reserve
            # the session before event FK/cart writes, so a concurrent final
            # cannot validate a cart while another product writer changes it.
            session = self.db.scalar(select(ShoppingSession).where(ShoppingSession.id == payload.session_id)
                                     .with_for_update().execution_options(populate_existing=True))
            if session is None:
                raise NotFoundError("Shopping session not found.")
            if session.cabinet_id != cabinet.id:
                raise ConflictError("Shopping session does not belong to this cabinet.")

        event = DeviceEvent(
            cabinet_id=payload.cabinet_id, session_id=payload.session_id,
            device_type=payload.device_type, device_code=payload.device_code,
            event_type=payload.event_type, correlation_id=payload.correlation_id,
            event_id=commerce_id, payload_json=payload.payload_json,
            interaction_sequence=interaction_sequence,
        )
        try:
            # Reserve the unique event before reading/mutating cart quantities.
            # On SQLite this also serializes writers; row locks protect other DBs.
            self.device_event_repository.create(event)
        except IntegrityError as exc:
            self.db.rollback()
            existing = self.db.scalar(select(DeviceEvent).where(DeviceEvent.event_id == commerce_id)) if commerce_id else None
            if existing is None and payload.correlation_id:
                existing = self.device_event_repository.get_by_correlation_id(payload.cabinet_id, payload.correlation_id)
            if existing is not None:
                return self._duplicate_ack(existing, payload)
            raise ConflictError("Failed to reserve device event due to a database conflict.") from exc

        if session is not None:
            # SQLite's event reservation acquires the writer lock; discard a
            # session snapshot read before a concurrent finalization committed.
            self.db.refresh(session)
            self._apply_session_transition(session, payload.event_type, payload.payload_json)
            if payload.event_type == DeviceEventType.PRODUCT_INTERACTION:
                self._apply_product_interaction(session, payload.payload_json or {})
                if interaction_sequence is not None and session.checkout_state is None:
                    session.checkout_state = "shopping"
                    session.checkout_version += 1

        try:
            if session:
                self.session_repository.update(session)
            self.db.commit()
            self.cart_committed_at_unix_ms = time.time() * 1000
            self.cart_committed_at_monotonic_ms = time.monotonic() * 1000
            self.db.refresh(event)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to persist device event due to a database conflict.") from exc
        return event

    @staticmethod
    def _commerce_body(body: dict | None) -> dict:
        body = dict(body or {})
        body.pop("correlation_id", None)
        evidence = dict(body.get("evidence") or {})
        evidence.pop("latency_trace", None)  # Delivery timestamps may differ on replay.
        body["evidence"] = evidence
        return body

    def _duplicate_ack(self, event: DeviceEvent, payload: DeviceEventCreate) -> DeviceEvent:
        if (event.cabinet_id != payload.cabinet_id or event.session_id != payload.session_id
                or event.event_type != payload.event_type or event.device_type != payload.device_type
                or event.device_code != payload.device_code
                or (payload.event_type == DeviceEventType.PRODUCT_INTERACTION
                    and self._commerce_body(event.payload_json) != self._commerce_body(payload.payload_json))):
            raise ConflictError("Event ID or correlation ID is already used for different evidence.")
        self.duplicate = True
        self.product_cart_ready = self._bundle_complete(event)
        return event

    def _bundle_children(self, session_id, group: str) -> list[dict]:
        return [event.payload_json for event in self.db.scalars(select(DeviceEvent).where(
            DeviceEvent.session_id == session_id,
            DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION,
        )) if (event.payload_json or {}).get("interaction_group_id") == group]

    def _bundle_complete(self, event: DeviceEvent) -> bool:
        payload = event.payload_json or {}
        items = (payload.get("evidence") or {}).get("bundle_items") or {}
        group = payload.get("interaction_group_id")
        if not group or len(items) <= 1:
            return True
        return set(items) == {child.get("sku_id") for child in self._bundle_children(event.session_id, group)}

    def _apply_product_interaction(self, session: ShoppingSession, payload: dict) -> None:
        self.db.scalar(select(ShoppingSession).where(ShoppingSession.id == session.id).with_for_update())
        service = SessionCartService(self.db)
        action, product, _, quantity = service.validate_product_event(cabinet_id=session.cabinet_id, payload=payload)
        group = payload.get("interaction_group_id")
        evidence = payload.get("evidence") or {}
        if not isinstance(evidence, dict):
            raise BusinessValidationError("Product event evidence must be an object.")
        items = evidence.get("bundle_items")
        if not group:
            service.apply_confirmed_product_event(session_id=session.id, cabinet_id=session.cabinet_id, payload=payload)
            return
        if not isinstance(group, str) or not isinstance(items, dict) or not items:
            raise BusinessValidationError("Interaction group requires a complete bundle item map.")
        if any(type(value) is not int or value < 1 for value in items.values()) or sum(items.values()) > settings.MAX_INTERACTION_BUNDLE_ITEMS:
            raise BusinessValidationError("Interaction bundle exceeds the configured item bound.")
        if items.get(product.sku) != quantity:
            raise BusinessValidationError("Child quantity does not match its bundle item map.")
        for sku, count in items.items():
            service.validate_product_event(cabinet_id=session.cabinet_id, payload={**payload, "sku_id": sku, "quantity": count})
        # Serialize group completion in databases with row-level locking. The
        # Pi's background HTTP worker is also serialized; this protects other
        # authenticated concurrent deliveries to the same session.
        self.db.scalar(select(ShoppingSession).where(ShoppingSession.id == session.id).with_for_update())
        children = [child for child in self._bundle_children(session.id, group) if child.get("event_id") != payload.get("event_id")]
        if any(child.get("sku_id") == product.sku for child in children):
            raise ConflictError("Interaction group already has an event for this SKU.")
        for child in children:
            if (
                (child.get("evidence") or {}).get("bundle_items") != items
                or child.get("action") != action
                or child.get("source_shelf") != payload.get("source_shelf")
                or child.get("destination_shelf") != payload.get("destination_shelf")
                or (child.get("evidence") or {}).get("weight_event_id") != (payload.get("evidence") or {}).get("weight_event_id")
            ):
                raise BusinessValidationError("Interaction group children contain conflicting evidence.")
        children.append(payload)
        self.product_cart_ready = set(items) == {child.get("sku_id") for child in children}
        if self.product_cart_ready:
            # Prior children are durable device events. The last child's
            # transaction applies the complete bundle, once, before broadcasting.
            for child in sorted(children, key=lambda value: value["sku_id"]):
                cart = service.apply_confirmed_product_event(session_id=session.id, cabinet_id=session.cabinet_id, payload=child, increment_version=False)
            cart.cart_version += 1
            self.db.flush()

    def list_device_events(self, *, offset: int = 0, limit: int = 100) -> tuple[list[DeviceEvent], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        events = self.device_event_repository.list_all(offset=offset, limit=limit)
        return events, len(events)

    def list_events_for_session(self, session_id: UUID, *, offset: int = 0, limit: int = 100) -> tuple[list[DeviceEvent], int]:
        session = self.session_repository.get_by_id(session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        events = self.device_event_repository.list_by_session_id(session_id, offset=offset, limit=limit)
        return events, len(events)

    def list_events_for_cabinet(self, cabinet_id: UUID, *, offset: int = 0, limit: int = 100) -> tuple[list[DeviceEvent], int]:
        cabinet = self.cabinet_repository.get_by_id(cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        events = self.device_event_repository.list_by_cabinet_id(cabinet_id, offset=offset, limit=limit)
        return events, len(events)

    def has_cart_ready_event(self, session_id: UUID) -> bool:
        return self.device_event_repository.has_event_type_for_session(session_id, DeviceEventType.CART_READY)

    def _apply_session_transition(
        self,
        session: ShoppingSession,
        event_type: DeviceEventType,
        payload_json: dict | None = None,
    ) -> None:
        now = datetime.now(timezone.utc)

        if event_type == DeviceEventType.CHECKOUT_STARTED:
            if session.status not in {ShoppingSessionStatus.SHOPPING, ShoppingSessionStatus.PENDING_CHECKOUT}:
                raise ConflictError("checkout_started requires an active shopping session.")
            if not payload_json or payload_json.get("lock_confirmed") is not True or not payload_json.get("door_closed_at_unix_ms"):
                raise BusinessValidationError("checkout_started requires physical close and known lock state.")
            transition_session(session, ShoppingSessionStatus.PENDING_CHECKOUT)
            session.closed_at = session.closed_at or now
            session.checkout_state = "processing"
            session.checkout_version += 1
            return

        if event_type in {DeviceEventType.DOOR_OPEN_WARNING, DeviceEventType.STUCK_OPEN}:
            if session.status != ShoppingSessionStatus.SHOPPING:
                raise ConflictError("Open-door safety event requires shopping state.")
            session.checkout_state = event_type.value
            session.checkout_version += 1
            return

        if event_type == DeviceEventType.UNLOCK_SENT:
            if session.status != ShoppingSessionStatus.AUTHORIZED:
                raise ConflictError("unlock_sent is only valid for authorized sessions.")
            # Demo cabinets currently use a relay/magnetic switch rather than a
            # reliable separate door-open signal. Treat a successful unlock as
            # the start of shopping so the app can show live cart updates
            # immediately; door_closed remains the checkout trigger.
            transition_session(session, ShoppingSessionStatus.SHOPPING)
            if session.opened_at is None:
                session.opened_at = now
            return

        if event_type == DeviceEventType.UNLOCK_FAILED:
            if session.status not in {ShoppingSessionStatus.AUTHORIZED, ShoppingSessionStatus.UNLOCKED}:
                raise ConflictError("unlock_failed is not valid for the current session state.")
            transition_session(session, ShoppingSessionStatus.FAILED)
            session.cancel_reason = "Unlock command failed."
            return

        if event_type == DeviceEventType.DOOR_OPENED:
            if session.status == ShoppingSessionStatus.SHOPPING:
                if session.opened_at is None:
                    session.opened_at = now
                return
            if session.status not in {ShoppingSessionStatus.AUTHORIZED, ShoppingSessionStatus.UNLOCKED}:
                raise ConflictError("door_opened is not valid for the current session state.")
            transition_session(session, ShoppingSessionStatus.SHOPPING)
            if session.opened_at is None:
                session.opened_at = now
            return

        if event_type == DeviceEventType.DOOR_CLOSED:
            if session.status not in {
                ShoppingSessionStatus.SHOPPING,
                ShoppingSessionStatus.UNLOCKED,  # ESP32 không có door sensor → có thể bỏ qua SHOPPING
            }:
                raise ConflictError("door_closed is only valid after the cabinet has been unlocked or shopping.")
            transition_session(session, ShoppingSessionStatus.PENDING_CHECKOUT)
            session.closed_at = now
            from app.models.session_cart import SessionCart
            from app.models.order import Order, OrderPaymentStatus
            events = list(self.db.scalars(select(DeviceEvent).where(
                DeviceEvent.session_id == session.id,
                DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION)))
            try:
                _, groups_complete = SessionCartService.authoritative_interaction_version(events)
            except BusinessValidationError:
                groups_complete = False
            cart = self.db.scalar(select(SessionCart).where(SessionCart.session_id == session.id))
            unpaid_order = self.db.scalar(select(Order.id).where(Order.session_id == session.id,
                Order.payment_status.in_([OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED])))
            unresolved = self.db.scalar(select(DeviceEvent.id).where(
                DeviceEvent.session_id == session.id, DeviceEvent.event_type == DeviceEventType.DOOR_CLOSED,
                DeviceEvent.payload_json["uncertain_events"].as_integer() > 0).limit(1))
            backend_empty = (cart is None or (cart.total_quantity == 0 and cart.subtotal == 0))
            if (payload_json and payload_json.get("empty_cart") is True
                    and payload_json.get("uncertain_events", 0) == 0
                    and backend_empty and groups_complete and unpaid_order is None and unresolved is None
                    and session.checkout_state not in {"review_required", "awaiting_events", "processing", "finalizing"}):
                transition_session(session, ShoppingSessionStatus.COMPLETED)
                session.completed_at = now
            return

        if event_type == DeviceEventType.CART_READY:
            if session.status != ShoppingSessionStatus.PENDING_CHECKOUT:
                raise ConflictError("cart_ready is only valid after the cabinet door has been closed.")
            return

        if event_type in {DeviceEventType.DEVICE_ONLINE, DeviceEventType.DEVICE_OFFLINE}:
            return

        if event_type == DeviceEventType.PRODUCT_INTERACTION:
            if session.status not in {
                ShoppingSessionStatus.SHOPPING,
                ShoppingSessionStatus.PENDING_CHECKOUT,
            }:
                raise ConflictError("product_interaction is only valid during shopping or checkout reconciliation.")
            return
