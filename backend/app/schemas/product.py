from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator, computed_field

from app.schemas.common import ORMBaseSchema


def _clean_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Value must not be blank.")
    return cleaned


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _whole_vnd(value: Decimal | None) -> Decimal | None:
    if value is not None and value != value.to_integral_value():
        raise ValueError("VND product prices must be whole amounts.")
    return value


class ProductCreateRequest(BaseModel):
    _validate_price = field_validator("unit_price")(_whole_vnd)
    sku: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=255)
    ai_class: str | None = Field(default=None, max_length=100)
    unit: str = Field(default="box", min_length=1, max_length=30)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    unit_weight_grams: float = Field(default=0, ge=0)
    weight_tolerance_grams: float = Field(default=10, gt=0)
    weight_mean_grams: float | None = Field(default=None, ge=0)
    weight_std_dev_grams: float | None = Field(default=None, ge=0)
    weight_min_grams: float | None = Field(default=None, ge=0)
    weight_max_grams: float | None = Field(default=None, ge=0)
    weight_sample_count: int = Field(default=0, ge=0)
    image_url: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str) -> str:
        return _clean_required(value).lower()

    @field_validator("name", "unit")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        return _clean_required(value)

    @field_validator("ai_class")
    @classmethod
    def normalize_ai_class(cls, value: str | None) -> str | None:
        cleaned = _clean_optional(value)
        return cleaned.lower() if cleaned else None

    @field_validator("image_url")
    @classmethod
    def clean_image_url(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class ProductUpdateRequest(BaseModel):
    _validate_price = field_validator("unit_price")(_whole_vnd)
    sku: str | None = Field(default=None, min_length=1, max_length=100)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    ai_class: str | None = Field(default=None, max_length=100)
    unit: str | None = Field(default=None, min_length=1, max_length=30)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    unit_weight_grams: float | None = Field(default=None, ge=0)
    weight_tolerance_grams: float | None = Field(default=None, gt=0)
    weight_mean_grams: float | None = Field(default=None, ge=0)
    weight_std_dev_grams: float | None = Field(default=None, ge=0)
    weight_min_grams: float | None = Field(default=None, ge=0)
    weight_max_grams: float | None = Field(default=None, ge=0)
    weight_sample_count: int | None = Field(default=None, ge=0)
    image_url: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str | None) -> str | None:
        return _clean_required(value).lower() if value is not None else None

    @field_validator("name", "unit")
    @classmethod
    def clean_required_text(cls, value: str | None) -> str | None:
        return _clean_required(value) if value is not None else None

    @field_validator("ai_class")
    @classmethod
    def normalize_ai_class(cls, value: str | None) -> str | None:
        cleaned = _clean_optional(value)
        return cleaned.lower() if cleaned else None

    @field_validator("image_url")
    @classmethod
    def clean_image_url(cls, value: str | None) -> str | None:
        return _clean_optional(value)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "ProductUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one product field must be provided.")
        return self


class ProductResponse(ORMBaseSchema):
    @computed_field
    @property
    def pricing_issue(self) -> str | None:
        return "FRACTIONAL_VND_PRICE" if self.unit_price != self.unit_price.to_integral_value() else None

    id: UUID
    sku: str
    name: str
    ai_class: str | None
    unit: str
    unit_price: Decimal
    unit_weight_grams: float
    weight_tolerance_grams: float
    weight_mean_grams: float | None
    weight_std_dev_grams: float | None
    weight_min_grams: float | None
    weight_max_grams: float | None
    weight_sample_count: int
    image_url: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProductListResponse(BaseModel):
    items: list[ProductResponse]
    total: int
    limit: int
    offset: int
