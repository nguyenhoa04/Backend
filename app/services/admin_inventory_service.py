from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.cabinet import Cabinet, CabinetStatus
from app.models.cabinet_inventory import CabinetInventory
from app.models.cabinet_refill_log import CabinetRefillLog
from app.models.cabinet_refill_log_item import CabinetRefillLogItem
from app.models.user import User
from app.repositories.cabinet_inventory_repository import CabinetInventoryRepository
from app.repositories.cabinet_refill_repository import CabinetRefillRepository
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.session_repository import SessionRepository
from app.schemas.admin_inventory import CabinetRefillRequest, RefillRequestItem


REFILLABLE_CABINET_STATUSES = (
    CabinetStatus.ACTIVE,
    CabinetStatus.MAINTENANCE,
)


class AdminInventoryService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.inventory_repository = CabinetInventoryRepository(db)
        self.refill_repository = CabinetRefillRepository(db)
        self.session_repository = SessionRepository(db)

    def get_cabinet_or_raise(self, cabinet_id: UUID) -> Cabinet:
        cabinet = self.cabinet_repository.get_by_id(cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        return cabinet

    def list_cabinet_inventory(self, cabinet_id: UUID) -> tuple[Cabinet, list[CabinetInventory], bool]:
        cabinet = self.get_cabinet_or_raise(cabinet_id)
        items = self.inventory_repository.list_by_cabinet_id(cabinet_id)
        has_active_session = self.session_repository.get_active_by_cabinet_id(cabinet_id) is not None
        return cabinet, items, has_active_session

    def list_refill_logs(
        self,
        cabinet_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[Cabinet, list[CabinetRefillLog]]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")

        cabinet = self.get_cabinet_or_raise(cabinet_id)
        logs = self.refill_repository.list_logs_by_cabinet_id(
            cabinet_id,
            offset=offset,
            limit=limit,
        )
        return cabinet, logs

    def refill_cabinet_inventory(
        self,
        cabinet_id: UUID,
        payload: CabinetRefillRequest,
        admin_user: User,
    ) -> tuple[CabinetRefillLog, list[dict[str, object]]]:
        cabinet = self.get_cabinet_or_raise(cabinet_id)
        self._validate_refillable_cabinet(cabinet)
        self._ensure_no_active_session(cabinet_id)
        self._ensure_unique_skus(payload.items)

        refill_log = CabinetRefillLog(
            cabinet_id=cabinet.id,
            admin_user_id=admin_user.id,
            note=payload.note,
        )

        result_items: list[dict[str, object]] = []

        try:
            self.refill_repository.create_log(refill_log)

            refill_log_items: list[CabinetRefillLogItem] = []
            for item in payload.items:
                inventory_item, quantity_before = self._upsert_inventory_item(cabinet.id, item)
                result_items.append(
                    {
                        "sku": inventory_item.sku,
                        "product_name": inventory_item.product_name,
                        "unit_price": inventory_item.unit_price,
                        "unit_weight_grams": inventory_item.unit_weight_grams,
                        "quantity_before": quantity_before,
                        "quantity_added": item.quantity_added,
                        "quantity_after": inventory_item.quantity,
                    }
                )
                refill_log_items.append(
                    CabinetRefillLogItem(
                        refill_log_id=refill_log.id,
                        sku=inventory_item.sku,
                        product_name=inventory_item.product_name,
                        unit_price=inventory_item.unit_price,
                        quantity_added=item.quantity_added,
                    )
                )

            self.refill_repository.create_log_items(refill_log_items)
            self.db.commit()
            self.db.refresh(refill_log)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to refill cabinet inventory due to a database conflict.") from exc

        return refill_log, result_items

    def _validate_refillable_cabinet(self, cabinet: Cabinet) -> None:
        if cabinet.status not in REFILLABLE_CABINET_STATUSES:
            raise ConflictError("Cabinet is not available for refill.")

    def _ensure_no_active_session(self, cabinet_id: UUID) -> None:
        if self.session_repository.get_active_by_cabinet_id(cabinet_id) is not None:
            raise ConflictError("Cabinet cannot be refilled while an active shopping session exists.")

    @staticmethod
    def _ensure_unique_skus(items: Sequence[RefillRequestItem]) -> None:
        seen: set[str] = set()
        for item in items:
            normalized = item.sku.strip().lower()
            if normalized in seen:
                raise BusinessValidationError("Duplicate SKUs are not allowed in a single refill request.")
            seen.add(normalized)

    def _upsert_inventory_item(self, cabinet_id: UUID, item: RefillRequestItem) -> tuple[CabinetInventory, int]:
        inventory_item = self.inventory_repository.get_by_cabinet_id_and_sku(cabinet_id, item.sku)
        if not inventory_item:
            inventory_item = CabinetInventory(
                cabinet_id=cabinet_id,
                sku=item.sku,
                product_name=item.product_name,
                unit_price=item.unit_price,
                unit_weight_grams=item.unit_weight_grams,
                quantity=item.quantity_added,
            )
            self.inventory_repository.create(inventory_item)
            return inventory_item, 0

        quantity_before = inventory_item.quantity
        inventory_item.product_name = item.product_name
        inventory_item.unit_price = item.unit_price
        inventory_item.unit_weight_grams = item.unit_weight_grams
        inventory_item.quantity += item.quantity_added
        self.inventory_repository.update(inventory_item)
        return inventory_item, quantity_before
