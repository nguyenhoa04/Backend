from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.session_cart_snapshot import SessionCartSnapshot
from app.repositories.session_cart_snapshot_repository import SessionCartSnapshotRepository
from app.repositories.session_repository import SessionRepository
from app.schemas.session import FinalizeCartItem, FinalizeCartRequest
from app.schemas.temp_cart_telemetry import TempCartTelemetryItem, TempCartTelemetryRequest


class SessionCartSnapshotService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.session_repository = SessionRepository(db)
        self.cart_snapshot_repository = SessionCartSnapshotRepository(db)

    def create_from_temp_cart(
        self,
        payload: TempCartTelemetryRequest,
        *,
        source: str = "pi",
    ) -> SessionCartSnapshot:
        session = self.session_repository.get_by_id(payload.session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        return self.create_snapshot(
            session_id=payload.session_id,
            source=source,
            items=payload.items,
            confidence=None,
            review_required=False,
        )

    def create_from_finalize_cart(
        self,
        session_id: UUID,
        payload: FinalizeCartRequest,
        *,
        source: str | None = None,
    ) -> SessionCartSnapshot:
        session = self.session_repository.get_by_id(session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        return self.create_snapshot(
            session_id=session_id,
            source=source or payload.source or "pi",
            items=payload.items,
            confidence=self._decimal_or_none(payload.confidence),
            review_required=False,
        )

    def create_snapshot(
        self,
        *,
        session_id: UUID,
        source: str,
        items: list[FinalizeCartItem] | list[TempCartTelemetryItem],
        confidence: Decimal | None,
        review_required: bool,
    ) -> SessionCartSnapshot:
        total_amount = self._calculate_total_amount(items)
        now = datetime.now(timezone.utc)
        snapshot = SessionCartSnapshot(
            session_id=session_id,
            source=source,
            items_json=jsonable_encoder(items),
            total_amount=total_amount,
            confidence=confidence,
            review_required=review_required,
            created_at=now,
        )
        try:
            self.cart_snapshot_repository.create(snapshot)
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to persist cart snapshot due to a database conflict.") from exc
        return snapshot

    def list_by_session_id(
        self,
        session_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[list[SessionCartSnapshot], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        session = self.session_repository.get_by_id(session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        snapshots = self.cart_snapshot_repository.list_by_session_id(session_id, offset=offset, limit=limit)
        return snapshots, len(snapshots)

    @staticmethod
    def _calculate_total_amount(items: list[FinalizeCartItem] | list[TempCartTelemetryItem]) -> Decimal:
        total = Decimal("0.00")
        for item in items:
            total += Decimal(str(item.unit_price)) * Decimal(item.quantity)
        return total

    @staticmethod
    def _decimal_or_none(value: float | int | Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return Decimal(str(value))
