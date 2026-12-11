import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.tier import TierResponse


class SubscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    started_at: datetime
    expires_at: datetime


class CurrentPlanResponse(BaseModel):
    """The plan of the signed-in user, its subscription and how much of it is used."""

    model_config = ConfigDict(from_attributes=True)

    tier: TierResponse
    subscription: SubscriptionResponse | None  # null on the free plan
    used_bytes: int
    shared_buckets: int


class SubscriptionRequest(BaseModel):
    """POST body: the plan to move to."""

    model_config = ConfigDict(extra="forbid")

    tier_id: uuid.UUID
