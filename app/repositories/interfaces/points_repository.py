import uuid
from collections.abc import Collection
from typing import Any, Protocol, runtime_checkable

from app.models import BonusEvent, BonusRule, LoginStreak, PointsAccount


@runtime_checkable
class PointsRepositoryProtocol(Protocol):
    def get_rule(self, rule_id: str) -> BonusRule | None: ...

    def lock_account(self, user_id: uuid.UUID) -> PointsAccount: ...

    def lock_login_streak(self, user_id: uuid.UUID) -> LoginStreak: ...

    def has_bonus(
        self,
        user_id: uuid.UUID,
        rule_ids: Collection[str],
        metadata: dict[str, Any] | None = None,
    ) -> bool: ...

    def add_bonus(
        self,
        account: PointsAccount,
        rule: BonusRule,
        metadata: dict[str, Any] | None = None,
    ) -> BonusEvent: ...
