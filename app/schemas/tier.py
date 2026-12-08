import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class TierResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: uuid.UUID
    type: str
    storage_limit_bytes: int
    price_ron: Decimal
    max_file_size_bytes: int
    max_shared_buckets: int | None  # None = unlimited
    description: str | None


class TierRequest(BaseModel):
    """POST and PUT body of /api/tiers."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    type: str = Field(min_length=2, max_length=20, pattern=r"^[a-z0-9_-]+$")
    storage_limit_bytes: int = Field(gt=0)
    price_ron: Decimal = Field(ge=0, max_digits=5, decimal_places=2)
    max_file_size_bytes: int = Field(gt=0)
    max_shared_buckets: int | None = Field(default=None, ge=0)  # None = unlimited
    description: str | None = Field(default=None, max_length=255)
