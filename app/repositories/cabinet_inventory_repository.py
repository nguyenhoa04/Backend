from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.cabinet_inventory import CabinetInventory


class CabinetInventoryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_by_cabinet_id(
        self,
        cabinet_id: UUID,
        *,
        active_products_only: bool = False,
    ) -> list[CabinetInventory]:
        stmt = (
            select(CabinetInventory)
            .options(joinedload(CabinetInventory.product))
            .order_by(CabinetInventory.product_name.asc(), CabinetInventory.sku.asc())
        )
        stmt = stmt.where(CabinetInventory.cabinet_id == cabinet_id)
        if active_products_only:
            stmt = stmt.where(CabinetInventory.product.has(is_active=True))
        return list(self.db.scalars(stmt).all())

    def get_by_cabinet_id_and_sku(self, cabinet_id: UUID, sku: str) -> CabinetInventory | None:
        stmt = (
            select(CabinetInventory)
            .options(joinedload(CabinetInventory.product))
            .where(
                CabinetInventory.cabinet_id == cabinet_id,
                func.lower(CabinetInventory.sku) == sku.strip().lower(),
            )
        )
        return self.db.scalar(stmt)

    def create(self, item: CabinetInventory) -> CabinetInventory:
        self.db.add(item)
        self.db.flush()
        self.db.refresh(item)
        return item

    def update(self, item: CabinetInventory) -> CabinetInventory:
        self.db.add(item)
        self.db.flush()
        self.db.refresh(item)
        return item
