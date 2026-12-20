import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    BonusEvent,
    BonusRule,
    LoginStreak,
    PointsAccount,
    PointsRedemption,
    RedemptionRule,
)


class PointsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_rule(self, rule_id: str) -> BonusRule | None:
        return self.session.get(BonusRule, rule_id)

    def get_account(self, user_id: uuid.UUID) -> PointsAccount | None:
        """The user's points account, without a lock: only to show it."""
        return self.session.get(PointsAccount, user_id)

    def get_login_streak(self, user_id: uuid.UUID) -> LoginStreak | None:
        return self.session.get(LoginStreak, user_id)

    def lock_account(self, user_id: uuid.UUID) -> PointsAccount:
        """The user's points account, locked until the transaction ends. Requests of the
        same user then change the balance one after the other, so a bonus given once
        cannot be given twice and the same points cannot be spent twice. Every user gets
        an account when created; one is added if it is missing."""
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

    def count_bonuses_since(
        self, user_id: uuid.UUID, rule_ids: Collection[str], since: datetime
    ) -> int:
        """How many bonuses of these rules the user got since `since`."""
        stmt = (
            select(func.count())
            .select_from(BonusEvent)
            .where(
                BonusEvent.user_id == user_id,
                BonusEvent.event_type.in_(rule_ids),
                BonusEvent.created_at >= since,
            )
        )
        return self.session.scalar(stmt) or 0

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

    def get_redemption_rule(self, rule_id: str) -> RedemptionRule | None:
        return self.session.get(RedemptionRule, rule_id)

    def list_redemption_rules(self) -> Sequence[RedemptionRule]:
        """The rewards, cheapest first."""
        return self.session.scalars(
            select(RedemptionRule).order_by(
                RedemptionRule.cost_points, RedemptionRule.id
            )
        ).all()

    def add_redemption(
        self,
        account: PointsAccount,
        rule: RedemptionRule,
        expires_at: datetime | None,
    ) -> PointsRedemption:
        """Record the redemption and take its cost from the balance, in the same
        transaction. The account must be locked (lock_account) and hold enough points."""
        redemption = PointsRedemption(
            user_id=account.user_id,
            reward_type=rule.id,
            points_spent=rule.cost_points,
            expires_at=expires_at,
        )
        account.balance -= rule.cost_points
        self.session.add(redemption)
        self.session.flush()
        return redemption

    def list_active_redemptions(
        self, user_id: uuid.UUID, reward_ids: Collection[str], now: datetime
    ) -> Sequence[PointsRedemption]:
        """The user's rewards of these types that did not expire yet (or never do)."""
        return self.session.scalars(
            select(PointsRedemption).where(
                PointsRedemption.user_id == user_id,
                PointsRedemption.reward_type.in_(reward_ids),
                or_(
                    PointsRedemption.expires_at.is_(None),
                    PointsRedemption.expires_at > now,
                ),
            )
        ).all()

    def list_bonuses(self, user_id: uuid.UUID) -> list[tuple[BonusEvent, str]]:
        """The user's bonuses with the description of their rule, newest first."""
        rows = self.session.execute(
            select(BonusEvent, BonusRule.description)
            .join(BonusRule, BonusRule.id == BonusEvent.event_type)
            .where(BonusEvent.user_id == user_id)
            .order_by(BonusEvent.created_at.desc())
        ).all()
        return [(bonus, description) for bonus, description in rows]

    def list_redemptions(
        self, user_id: uuid.UUID
    ) -> list[tuple[PointsRedemption, str]]:
        """The user's redemptions with the description of their reward, newest first."""
        rows = self.session.execute(
            select(PointsRedemption, RedemptionRule.description)
            .join(RedemptionRule, RedemptionRule.id == PointsRedemption.reward_type)
            .where(PointsRedemption.user_id == user_id)
            .order_by(PointsRedemption.created_at.desc())
        ).all()
        return [(redemption, description) for redemption, description in rows]
