import logging
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.models import BonusEvent, BonusRuleId, RedemptionRuleId, User
from app.repositories.interfaces import PointsRepositoryProtocol, UnitOfWork
from app.services.exceptions import BusinessRuleError, NotFoundError
from app.services.results import (
    PointsHistoryEntry,
    PointsSummary,
    RedemptionResult,
    Reward,
)
from app.services.reward_rules import REDEEMABLE_REWARDS

logger = logging.getLogger(__name__)

# The calendar day of a sign-in is the day in Romania, where the users are.
DAY_TIME_ZONE = ZoneInfo("Europe/Bucharest")
STREAK_DAYS = 7

# Detected from the content, so renaming a file does not change its type.
DOCUMENT_TYPES = frozenset(
    {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
)
MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "video/mp4"})
UPLOAD_RULES = (BonusRuleId.UPLOAD_DOCUMENT, BonusRuleId.UPLOAD_MEDIA)
DAILY_UPLOAD_BONUSES = 5
REWARD_NOT_FOUND = "The selected reward does not exist."
REWARD_NOT_AVAILABLE = "This reward cannot be redeemed yet."
UNLIMITED_SHARED_BUCKETS = "Your plan already allows any number of shared buckets."


def upload_rule(mime_type: str | None) -> BonusRuleId | None:
    """B1 for a document, B2 for a media file, None for any other type."""
    if mime_type in DOCUMENT_TYPES:
        return BonusRuleId.UPLOAD_DOCUMENT
    if mime_type in MEDIA_TYPES:
        return BonusRuleId.UPLOAD_MEDIA
    return None


class PointsService:
    def __init__(self, session: UnitOfWork, points: PointsRepositoryProtocol) -> None:
        self.session = session
        self.points = points

    def award(
        self,
        user_id: uuid.UUID,
        rule_id: BonusRuleId,
        metadata: dict[str, Any] | None = None,
    ) -> BonusEvent:
        """Record the bonus of a rule and add its points to the user's balance, in the
        current transaction. The caller checks the rule's condition and commits."""
        rule = self.points.get_rule(rule_id)
        if rule is None:
            raise NotFoundError(f"The bonus rule '{rule_id}' does not exist.")
        account = self.points.lock_account(user_id)
        bonus = self.points.add_bonus(account, rule, metadata)
        logger.info(
            "%d points awarded to user %s for %s (balance %d)",
            rule.points,
            user_id,
            rule.id,
            account.balance,
        )
        return bonus

    def reward_upload(
        self,
        user_id: uuid.UUID,
        file_id: uuid.UUID,
        mime_type: str | None,
        content_hash: str,
    ) -> int:
        """B3 for the user's first file. B1 or B2 for a document or a media file, once
        for each content and at most DAILY_UPLOAD_BONUSES times a day: a duplicate, or a
        file deleted and uploaded again, gets nothing. Returns the points awarded."""
        awarded = 0
        file = {"file_id": str(file_id)}
        with self._transaction(user_id):
            if not self.points.has_bonus(user_id, [BonusRuleId.FIRST_UPLOAD]):
                awarded += self._award(user_id, BonusRuleId.FIRST_UPLOAD, file)
            rule = upload_rule(mime_type)
            content = {"content_hash": content_hash}
            if (
                rule is not None
                and not self.points.has_bonus(user_id, UPLOAD_RULES, content)
                and self._upload_bonuses_today(user_id) < DAILY_UPLOAD_BONUSES
            ):
                awarded += self._award(user_id, rule, file | content)
        return awarded

    def record_login(self, user_id: uuid.UUID, logged_in_at: datetime) -> int:
        """B4 for the first sign-in of a day, and B5 every 7 days in a row. Updates the
        user's login streak. Returns the points awarded."""
        day = logged_in_at.astimezone(DAY_TIME_ZONE).date()
        awarded = 0
        with self._transaction(user_id):
            streak = self.points.lock_login_streak(user_id)
            last = streak.last_login_date
            if last is not None and last >= day:
                return 0  # already counted today
            if last == day - timedelta(days=1):
                streak.current_streak += 1
            else:
                streak.current_streak = 1
            streak.longest_streak = max(streak.longest_streak, streak.current_streak)
            streak.last_login_date = day

            awarded += self._award(
                user_id, BonusRuleId.DAILY_LOGIN, {"day": day.isoformat()}
            )
            if streak.current_streak % STREAK_DAYS == 0:
                awarded += self._award(
                    user_id,
                    BonusRuleId.LOGIN_STREAK,
                    {"day": day.isoformat(), "streak": streak.current_streak},
                )
        return awarded

    def reward_dedup_enabled(self, user_id: uuid.UUID) -> int:
        """B6, the first time the user turns deduplication on. Returns the points
        awarded."""
        with self._transaction(user_id):
            if self.points.has_bonus(user_id, [BonusRuleId.DEDUP_ENABLED]):
                return 0
            return self._award(user_id, BonusRuleId.DEDUP_ENABLED)

    def get_summary(self, user_id: uuid.UUID) -> PointsSummary:
        """The user's balance and login streak."""
        account = self.points.get_account(user_id)
        streak = self.points.get_login_streak(user_id)
        return PointsSummary(
            balance=account.balance if account is not None else 0,
            current_streak=streak.current_streak if streak is not None else 0,
            longest_streak=streak.longest_streak if streak is not None else 0,
            last_login_date=streak.last_login_date if streak is not None else None,
        )

    def get_history(self, user_id: uuid.UUID) -> list[PointsHistoryEntry]:
        """The points the user earned and spent, newest first."""
        earned = [
            PointsHistoryEntry(
                kind="earned",
                rule_id=bonus.event_type,
                description=description,
                points=bonus.points_earned,
                created_at=bonus.created_at,
                expires_at=None,
            )
            for bonus, description in self.points.list_bonuses(user_id)
        ]
        spent = [
            PointsHistoryEntry(
                kind="spent",
                rule_id=redemption.reward_type,
                description=description,
                points=-redemption.points_spent,
                created_at=redemption.created_at,
                expires_at=redemption.expires_at,
            )
            for redemption, description in self.points.list_redemptions(user_id)
        ]
        return sorted(earned + spent, key=lambda entry: entry.created_at, reverse=True)

    def list_rewards(self) -> list[Reward]:
        """Every reward of the specification, and whether it can be redeemed yet."""
        return [
            Reward(
                id=rule.id,
                description=rule.description,
                cost_points=rule.cost_points,
                benefit_description=rule.benefit_description,
                duration_days=rule.duration_days,
                available=rule.id in REDEEMABLE_REWARDS,
            )
            for rule in self.points.list_redemption_rules()
        ]

    def redeem(self, user: User, reward_id: str) -> RedemptionResult:
        """Spend points on a reward. The balance is checked and lowered with the points
        account locked, so two requests cannot spend the same points. QuotaService
        applies the reward while it lasts."""
        rule = self.points.get_redemption_rule(reward_id)
        if rule is None:
            raise NotFoundError(REWARD_NOT_FOUND)
        if rule.id not in REDEEMABLE_REWARDS:
            raise BusinessRuleError(REWARD_NOT_AVAILABLE)
        if (
            rule.id == RedemptionRuleId.EXTRA_SHARED_BUCKET
            and user.tier.max_shared_buckets is None
        ):
            raise BusinessRuleError(UNLIMITED_SHARED_BUCKETS)

        now = datetime.now(UTC)
        expires_at = (
            now + timedelta(days=rule.duration_days) if rule.duration_days else None
        )
        with self._transaction(user.id):
            account = self.points.lock_account(user.id)
            if account.balance < rule.cost_points:
                raise BusinessRuleError(
                    f"Not enough points: '{rule.description}' costs {rule.cost_points} "
                    f"and you have {account.balance}."
                )
            redemption = self.points.add_redemption(account, rule, expires_at)
        logger.info(
            "User %s spent %d points on %s (balance %d)",
            user.id,
            rule.cost_points,
            rule.id,
            account.balance,
        )
        return RedemptionResult(
            id=redemption.id,
            reward_id=rule.id,
            points_spent=redemption.points_spent,
            created_at=redemption.created_at,
            expires_at=redemption.expires_at,
            balance=account.balance,
        )

    def _award(
        self,
        user_id: uuid.UUID,
        rule_id: BonusRuleId,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        return self.award(user_id, rule_id, metadata).points_earned

    def _upload_bonuses_today(self, user_id: uuid.UUID) -> int:
        """B1 and B2 bonuses the user got today. Counted with the points account locked
        (_transaction), so parallel uploads cannot pass the daily limit together."""
        day = datetime.now(UTC).astimezone(DAY_TIME_ZONE).date()
        since = datetime.combine(day, time.min, tzinfo=DAY_TIME_ZONE)
        return self.points.count_bonuses_since(user_id, UPLOAD_RULES, since)

    @contextmanager
    def _transaction(self, user_id: uuid.UUID) -> Generator[None]:
        """Locks the user's points account first, so the checks and the awards of one
        user never run at the same time, then commits; rolls back on an error."""
        try:
            self.points.lock_account(user_id)
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
