from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.cabinet_inventory import CabinetInventory
from app.models.product import Product
from app.repositories.product_repository import ProductRepository
from app.schemas.product import ProductCreateRequest, ProductUpdateRequest


class ProductService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = ProductRepository(db)

    def list_products(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
        search: str | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[Product], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        products = self.repository.list_all(
            offset=offset,
            limit=limit,
            search=search,
            is_active=is_active,
        )
        total = self.repository.count(search=search, is_active=is_active)
        return products, total

    def get_product(self, product_id: UUID) -> Product:
        product = self.repository.get_by_id(product_id)
        if product is None:
            raise NotFoundError("Product not found.")
        return product

    def create_product(self, payload: ProductCreateRequest) -> Product:
        self._ensure_unique_sku(payload.sku)
        self._ensure_unique_ai_class(payload.ai_class)
        product = Product(**payload.model_dump())
        try:
            self.repository.create(product)
            self.db.commit()
            self.db.refresh(product)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("A product with this SKU or AI class already exists.") from exc
        return product

    def update_product(self, product_id: UUID, payload: ProductUpdateRequest) -> Product:
        product = self.get_product(product_id)
        changes = payload.model_dump(exclude_unset=True)

        if "sku" in changes and changes["sku"] != product.sku:
            self._ensure_unique_sku(changes["sku"], excluding_id=product.id)
        if "ai_class" in changes and changes["ai_class"] != product.ai_class:
            self._ensure_unique_ai_class(changes["ai_class"], excluding_id=product.id)

        for field, value in changes.items():
            setattr(product, field, value)

        try:
            self.repository.update(product)
            self._sync_inventory_snapshots(product)
            self.db.commit()
            self.db.refresh(product)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Product update conflicts with an existing SKU or AI class.") from exc
        return product

    def _ensure_unique_sku(self, sku: str, *, excluding_id: UUID | None = None) -> None:
        existing = self.repository.get_by_sku(sku)
        if existing is not None and existing.id != excluding_id:
            raise ConflictError("A product with this SKU already exists.")

    def _ensure_unique_ai_class(
        self,
        ai_class: str | None,
        *,
        excluding_id: UUID | None = None,
    ) -> None:
        if ai_class is None:
            return
        existing = self.repository.get_by_ai_class(ai_class)
        if existing is not None and existing.id != excluding_id:
            raise ConflictError("A product with this AI class already exists.")

    def _sync_inventory_snapshots(self, product: Product) -> None:
        for item in self.db.query(CabinetInventory).filter(CabinetInventory.product_id == product.id):
            item.sku = product.sku
            item.product_name = product.name
            item.unit_price = product.unit_price
            item.unit_weight_grams = product.unit_weight_grams
            self.db.add(item)
