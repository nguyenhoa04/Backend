from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.product import (
    ProductCreateRequest,
    ProductListResponse,
    ProductResponse,
    ProductUpdateRequest,
)
from app.services.product_service import ProductService


router = APIRouter()


@router.get("", response_model=ProductListResponse, summary="List products")
def list_products(
    db: DBSessionDep,
    _: CurrentAdminUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    search: str | None = Query(default=None, max_length=255),
    is_active: bool | None = Query(default=None),
) -> ProductListResponse:
    service = ProductService(db)
    try:
        products, total = service.list_products(
            offset=offset,
            limit=limit,
            search=search,
            is_active=is_active,
        )
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ProductListResponse(items=products, total=total, limit=limit, offset=offset)


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create product",
    responses={409: {"model": ErrorEnvelopeResponse}},
)
def create_product(
    payload: ProductCreateRequest,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> ProductResponse:
    try:
        return ProductService(db).create_product(payload)
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Get product",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_product(
    product_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> ProductResponse:
    try:
        return ProductService(db).get_product(product_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Update or activate/deactivate product",
    description="Update the product catalog record. Use is_active=false to stop selling it while preserving history.",
    responses={
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
    },
)
def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> ProductResponse:
    service = ProductService(db)
    try:
        return service.update_product(product_id, payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
