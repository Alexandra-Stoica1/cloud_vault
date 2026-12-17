from enum import StrEnum

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, sql_in


class BonusFrequency(StrEnum):
    ONCE = "once"
    PER_ACTION = "per_action"
    DAILY = "daily"
    PER_THRESHOLD = "per_threshold"


class BonusRuleId(StrEnum):
    """The ids of the rows in bonus_rules (seeded by a migration), B1-B15 in the
    specification."""

    UPLOAD_DOCUMENT = "upload_document"  # B1
    UPLOAD_MEDIA = "upload_media"  # B2
    FIRST_UPLOAD = "first_upload"  # B3
    DAILY_LOGIN = "daily_login"  # B4
    LOGIN_STREAK = "login_streak_7"  # B5
    DEDUP_ENABLED = "dedup_enabled"  # B6
    DUPLICATE_REMOVED = "duplicate_removed"  # B7
    MANUAL_CLEANUP = "manual_cleanup"  # B8
    SHARED_BUCKET = "shared_bucket"  # B9
    REFERRAL = "referral"  # B10
    PROFILE_COMPLETED = "profile_completed"  # B11
    STORAGE_MILESTONE = "storage_milestone"  # B12
    FILE_ORGANIZED = "file_organized"  # B13
    PUBLIC_LINK = "public_link"  # B14
    PUBLIC_LINK_VIEWS = "public_link_views"  # B15


class BonusRule(Base):
    """Reference data: an action that grants points (id = bonus_events.event_type)."""

    __tablename__ = "bonus_rules"
    __table_args__ = (
        CheckConstraint(sql_in("frequency", BonusFrequency), name="frequency_valid"),
        CheckConstraint("points > 0", name="points_positive"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    frequency: Mapped[str] = mapped_column(String(20), nullable=False)
    condition_notes: Mapped[str | None] = mapped_column(String(500))
