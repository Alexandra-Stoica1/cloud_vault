import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.models import (
    BonusEvent,
    BonusRule,
    LoginStreak,
    PointsAccount,
    PointsRedemption,
    RedemptionRule,
)


@runtime_checkable
class PointsRepositoryProtocol(Protocol):
    def get_rule(self, rule_id: str) -> BonusRule | None: ...

    def get_account(self, user_id: uuid.UUID) -> PointsAccount | None: ...

    def get_login_streak(self, user_id: uuid.UUID) -> LoginStreak | None: ...

    def lock_account(self, user_id: uuid.UUID) -> PointsAccount: ...

    def lock_login_streak(self, user_id: uuid.UUID) -> LoginStreak: ...

    def has_bonus(
        self,
        user_id: uuid.UUID,
        rule_ids: Collection[str],
        metadata: dict[str, Any] | None = None,
    ) -> bool: ...

    def count_bonuses_since(
        self, user_id: uuid.UUID, rule_ids: Collection[str], since: datetime
    ) -> int: ...

    def add_bonus(
        self,
        account: PointsAccount,
        rule: BonusRule,
        metadata: dict[str, Any] | None = None,
    ) -> BonusEvent: ...

    def get_redemption_rule(self, rule_id: str) -> RedemptionRule | None: ...

    def list_redemption_rules(self) -> Sequence[RedemptionRule]: ...

    def add_redemption(
        self,
        account: PointsAccount,
        rule: RedemptionRule,
        expires_at: datetime | None,
    ) -> PointsRedemption: ...

    def list_active_redemptions(
        self, user_id: uuid.UUID, reward_ids: Collection[str], now: datetime
    ) -> Sequence[PointsRedemption]: ...

    def list_bonuses(self, user_id: uuid.UUID) -> list[tuple[BonusEvent, str]]: ...

    def list_redemptions(
        self, user_id: uuid.UUID
    ) -> list[tuple[PointsRedemption, str]]: ...
