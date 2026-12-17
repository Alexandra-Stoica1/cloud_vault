import logging
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.models import BonusEvent, BonusRuleId
from app.repositories.interfaces import PointsRepositoryProtocol, UnitOfWork
from app.services.exceptions import NotFoundError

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
        for each content: a duplicate, or a file deleted and uploaded again, gets
        nothing. Returns the points awarded."""
        awarded = 0
        file = {"file_id": str(file_id)}
        with self._transaction(user_id):
            if not self.points.has_bonus(user_id, [BonusRuleId.FIRST_UPLOAD]):
                awarded += self._award(user_id, BonusRuleId.FIRST_UPLOAD, file)
            rule = upload_rule(mime_type)
            content = {"content_hash": content_hash}
            if rule is not None and not self.points.has_bonus(
                user_id, UPLOAD_RULES, content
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

    def _award(
        self,
        user_id: uuid.UUID,
        rule_id: BonusRuleId,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        return self.award(user_id, rule_id, metadata).points_earned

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
