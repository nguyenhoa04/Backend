from uuid import UUID

from sqlalchemy import select

from app.models.cabinet_inventory import CabinetInventory
from app.repositories.base import BaseRepository


class CabinetInventoryRepository(BaseRepository[CabinetInventory]):
    model = CabinetInventory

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
