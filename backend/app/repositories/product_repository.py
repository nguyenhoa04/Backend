from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.product import Product


class ProductRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, product_id: UUID) -> Product | None:
        return self.db.get(Product, product_id)

    def get_by_sku(self, sku: str) -> Product | None:
        stmt = select(Product).where(func.lower(Product.sku) == sku.strip().lower())
        return self.db.scalar(stmt)

    def get_by_ai_class(self, ai_class: str) -> Product | None:
        stmt = select(Product).where(func.lower(Product.ai_class) == ai_class.strip().lower())
        return self.db.scalar(stmt)

    def list_all(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
        search: str | None = None,
        is_active: bool | None = None,
    ) -> list[Product]:
        stmt = select(Product)
        stmt = self._apply_filters(stmt, search=search, is_active=is_active)
        stmt = stmt.order_by(Product.name.asc(), Product.sku.asc()).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())

    def count(self, *, search: str | None = None, is_active: bool | None = None) -> int:
        stmt = select(func.count()).select_from(Product)
        stmt = self._apply_filters(stmt, search=search, is_active=is_active)
        return int(self.db.scalar(stmt) or 0)

    def list_active(self) -> list[Product]:
        stmt = select(Product).where(Product.is_active.is_(True)).order_by(Product.name.asc())
        return list(self.db.scalars(stmt).all())

    def create(self, product: Product) -> Product:
        self.db.add(product)
        self.db.flush()
        return product

    def update(self, product: Product) -> Product:
        self.db.add(product)
        self.db.flush()
        return product

    @staticmethod
    def _apply_filters(stmt, *, search: str | None, is_active: bool | None):
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Product.sku.ilike(pattern),
                    Product.name.ilike(pattern),
                    Product.ai_class.ilike(pattern),
                )
            )
        if is_active is not None:
            stmt = stmt.where(Product.is_active.is_(is_active))
        return stmt
