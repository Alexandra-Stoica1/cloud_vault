import uuid
from collections.abc import Collection
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BonusEvent, BonusRule, LoginStreak, PointsAccount


class PointsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_rule(self, rule_id: str) -> BonusRule | None:
        return self.session.get(BonusRule, rule_id)

    def lock_account(self, user_id: uuid.UUID) -> PointsAccount:
        """The user's points account, locked until the transaction ends. Requests of the
        same user then award points one after the other, so a bonus that is given once
        cannot be given twice. Every user gets an account when created; one is added if
        it is missing."""
        account = self.session.scalar(
            select(PointsAccount)
            .where(PointsAccount.user_id == user_id)
            .with_for_update()
        )
        if account is None:
            account = PointsAccount(user_id=user_id, balance=0)
            self.session.add(account)
            self.session.flush()
        return account

    def lock_login_streak(self, user_id: uuid.UUID) -> LoginStreak:
        """Like lock_account, for the user's login streak."""
        streak = self.session.scalar(
            select(LoginStreak).where(LoginStreak.user_id == user_id).with_for_update()
        )
        if streak is None:
            streak = LoginStreak(user_id=user_id, current_streak=0, longest_streak=0)
            self.session.add(streak)
            self.session.flush()
        return streak

    def has_bonus(
        self,
        user_id: uuid.UUID,
        rule_ids: Collection[str],
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        """Whether the user already got one of the rules; with `metadata`, only bonuses
        whose metadata contains those values count (e.g. the same content hash)."""
        stmt = select(BonusEvent.id).where(
            BonusEvent.user_id == user_id, BonusEvent.event_type.in_(rule_ids)
        )
        if metadata:
            stmt = stmt.where(BonusEvent.metadata_.contains(metadata))
        return self.session.scalar(stmt.limit(1)) is not None

    def add_bonus(
        self,
        account: PointsAccount,
        rule: BonusRule,
        metadata: dict[str, Any] | None = None,
    ) -> BonusEvent:
        """Record the bonus and add its points to the balance, in the same transaction.
        The account must be locked (lock_account)."""
        bonus = BonusEvent(
            user_id=account.user_id,
            event_type=rule.id,
            points_earned=rule.points,
            metadata_=metadata,
        )
        account.balance += rule.points
        self.session.add(bonus)
        self.session.flush()
        return bonus
