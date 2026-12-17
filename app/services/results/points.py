import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal


@dataclass(frozen=True)
class PointsSummary:
    balance: int
    current_streak: int  # days in a row with a sign-in
    longest_streak: int
    last_login_date: date | None


@dataclass(frozen=True)
class PointsHistoryEntry:
    kind: Literal["earned", "spent"]
    rule_id: str  # bonus_rules.id or redemption_rules.id
    description: str
    points: int  # negative when spent
    created_at: datetime
    expires_at: datetime | None  # when a reward ends; None = permanent, or earned


@dataclass(frozen=True)
class Reward:
    id: str
    description: str
    cost_points: int
    benefit_description: str
    duration_days: int | None  # None = permanent
    available: bool  # False: the application does not apply it yet


@dataclass(frozen=True)
class RedemptionResult:
    id: uuid.UUID
    reward_id: str
    points_spent: int
    created_at: datetime
    expires_at: datetime | None  # None = permanent
    balance: int  # after the redemption
