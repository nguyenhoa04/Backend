from datetime import datetime
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.cabinet import Cabinet
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product


class InventoryMovementRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_all(
        self,
        *,
        offset: int,
        limit: int,
        cabinet_id: UUID | None = None,
        product_id: UUID | None = None,
        movement_type: str | None = None,
        search: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> list[InventoryMovement]:
        stmt = select(InventoryMovement).options(
            joinedload(InventoryMovement.cabinet),
            joinedload(InventoryMovement.product),
            joinedload(InventoryMovement.actor_user),
        )
        stmt = self._apply_filters(
            stmt,
            cabinet_id=cabinet_id,
            product_id=product_id,
            movement_type=movement_type,
            search=search,
            created_from=created_from,
            created_to=created_to,
        )
        stmt = stmt.order_by(
            InventoryMovement.created_at.desc(),
            InventoryMovement.id.desc(),
        ).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())

    def count_and_totals(
        self,
        *,
        cabinet_id: UUID | None = None,
        product_id: UUID | None = None,
        movement_type: str | None = None,
        search: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> tuple[int, int, int]:
        stmt = select(
            func.count(InventoryMovement.id),
            func.coalesce(
                func.sum(
                    case(
                        (InventoryMovement.quantity_delta > 0, InventoryMovement.quantity_delta),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (InventoryMovement.quantity_delta < 0, -InventoryMovement.quantity_delta),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        stmt = self._apply_filters(
            stmt,
            cabinet_id=cabinet_id,
            product_id=product_id,
            movement_type=movement_type,
            search=search,
            created_from=created_from,
            created_to=created_to,
        )
        row = self.db.execute(stmt).one()
        return int(row[0]), int(row[1]), int(row[2])

    @staticmethod
    def _apply_filters(
        stmt,
        *,
        cabinet_id: UUID | None,
        product_id: UUID | None,
        movement_type: str | None,
        search: str | None,
        created_from: datetime | None,
        created_to: datetime | None,
    ):
        if cabinet_id is not None:
            stmt = stmt.where(InventoryMovement.cabinet_id == cabinet_id)
        if product_id is not None:
            stmt = stmt.where(InventoryMovement.product_id == product_id)
        if movement_type:
            stmt = stmt.where(
                func.lower(InventoryMovement.movement_type) == movement_type.strip().lower()
            )
        if created_from is not None:
            stmt = stmt.where(InventoryMovement.created_at >= created_from)
        if created_to is not None:
            stmt = stmt.where(InventoryMovement.created_at <= created_to)
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.join(InventoryMovement.product).join(InventoryMovement.cabinet).where(
                or_(
                    Product.sku.ilike(pattern),
                    Product.name.ilike(pattern),
                    Cabinet.cabinet_code.ilike(pattern),
                    Cabinet.name.ilike(pattern),
                    InventoryMovement.reference_code.ilike(pattern),
                    InventoryMovement.reason.ilike(pattern),
                )
            )
        return stmt
