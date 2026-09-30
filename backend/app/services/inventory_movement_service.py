from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, NotFoundError
from app.models.inventory_movement import InventoryMovement
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.inventory_movement_repository import InventoryMovementRepository


class InventoryMovementService:
    def __init__(self, db: Session) -> None:
        self.repository = InventoryMovementRepository(db)
        self.cabinet_repository = CabinetRepository(db)

    def list_movements(
        self,
        *,
        offset: int = 0,
        limit: int = 50,
        cabinet_id: UUID | None = None,
        product_id: UUID | None = None,
        movement_type: str | None = None,
        search: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> tuple[list[InventoryMovement], int, int, int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        if created_from is not None and created_to is not None and created_from > created_to:
            raise BusinessValidationError("created_from must be before or equal to created_to.")
        if cabinet_id is not None and self.cabinet_repository.get_by_id(cabinet_id) is None:
            raise NotFoundError("Cabinet not found.")

        filters = {
            "cabinet_id": cabinet_id,
            "product_id": product_id,
            "movement_type": movement_type,
            "search": search,
            "created_from": created_from,
            "created_to": created_to,
        }
        movements = self.repository.list_all(offset=offset, limit=limit, **filters)
        total, quantity_in, quantity_out = self.repository.count_and_totals(**filters)
        return movements, total, quantity_in, quantity_out
