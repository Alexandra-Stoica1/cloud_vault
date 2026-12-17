import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PointsSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    balance: int
    current_streak: int  # days in a row with a sign-in
    longest_streak: int
    last_login_date: date | None


class PointsHistoryResponse(BaseModel):
    """One change of the balance: points earned (a bonus) or spent (a reward)."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["earned", "spent"]
    rule_id: str
    description: str
    points: int  # negative when spent
    created_at: datetime
    expires_at: datetime | None  # when a reward ends; null = permanent, or earned


class RewardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    description: str
    cost_points: int
    benefit_description: str
    duration_days: int | None  # null = permanent
    available: bool  # false: it cannot be redeemed yet


class RedemptionRequest(BaseModel):
    """POST body: the reward to redeem."""

    model_config = ConfigDict(extra="forbid")

    reward_id: str = Field(min_length=1, max_length=50)


class RedemptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reward_id: str
    points_spent: int
    created_at: datetime
    expires_at: datetime | None  # null = permanent
    balance: int  # after the redemption
