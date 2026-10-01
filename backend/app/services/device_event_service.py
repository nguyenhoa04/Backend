from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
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

    def create_device_event(self, payload: DeviceEventCreate) -> DeviceEvent:
        cabinet = self.cabinet_repository.get_by_id(payload.cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not active.")

        if payload.correlation_id:
            existing_event = self.device_event_repository.get_by_correlation_id(
                payload.cabinet_id,
                payload.correlation_id,
            )
            if existing_event:
                if (
                    existing_event.session_id != payload.session_id
                    or existing_event.event_type != payload.event_type
                    or existing_event.device_type != payload.device_type
                    or existing_event.device_code != payload.device_code
                ):
                    raise ConflictError("Correlation ID is already used for a different device event.")
                return existing_event

        session = None
        if payload.session_id:
            session = self.session_repository.get_by_id(payload.session_id)
            if not session:
                raise NotFoundError("Shopping session not found.")
            if session.cabinet_id != cabinet.id:
                raise ConflictError("Shopping session does not belong to this cabinet.")
            self._apply_session_transition(session, payload.event_type, payload.payload_json)
            if payload.event_type == DeviceEventType.PRODUCT_INTERACTION:
                SessionCartService(self.db).apply_confirmed_product_event(
                    session_id=session.id,
                    cabinet_id=cabinet.id,
                    payload=payload.payload_json or {},
                )

        event = DeviceEvent(
            cabinet_id=payload.cabinet_id,
            session_id=payload.session_id,
            device_type=payload.device_type,
            device_code=payload.device_code,
            event_type=payload.event_type,
            correlation_id=payload.correlation_id,
            payload_json=payload.payload_json,
        )

        try:
            self.device_event_repository.create(event)
            if session:
                self.session_repository.update(session)
            self.db.commit()
            self.db.refresh(event)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to persist device event due to a database conflict.") from exc
        return event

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
            if (payload_json and payload_json.get("empty_cart") is True
                    and payload_json.get("uncertain_events", 0) == 0):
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
