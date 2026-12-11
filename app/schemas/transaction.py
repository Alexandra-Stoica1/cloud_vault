import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import AliasPath, BaseModel, ConfigDict, Field


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    amount: Decimal
    currency: str
    tier_id: uuid.UUID = Field(validation_alias="tier_purchased_id")
    tier: str = Field(validation_alias=AliasPath("tier_purchased", "type"))
    status: str
    created_at: datetime
