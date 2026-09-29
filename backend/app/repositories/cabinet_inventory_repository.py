from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cabinet_inventory import CabinetInventory


class CabinetInventoryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_by_cabinet_id(self, cabinet_id: UUID) -> list[CabinetInventory]:
        stmt = (
            select(CabinetInventory)
            .where(CabinetInventory.cabinet_id == cabinet_id)
            .order_by(CabinetInventory.product_name.asc(), CabinetInventory.sku.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get_by_cabinet_id_and_sku(self, cabinet_id: UUID, sku: str) -> CabinetInventory | None:
        stmt = select(CabinetInventory).where(
            CabinetInventory.cabinet_id == cabinet_id,
            CabinetInventory.sku == sku,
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
