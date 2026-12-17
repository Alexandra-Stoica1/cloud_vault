"""seed_bonus_and_redemption_rules

Revision ID: b62e74d485b6
Revises: 86ba4177783b
Create Date: 2026-12-17 10:52:01.361564+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b62e74d485b6"
down_revision: str | Sequence[str] | None = "86ba4177783b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


bonus_rules_table = sa.table(
    "bonus_rules",
    sa.column("id", sa.String),
    sa.column("description", sa.String),
    sa.column("points", sa.Integer),
    sa.column("frequency", sa.String),
    sa.column("condition_notes", sa.String),
)

redemption_rules_table = sa.table(
    "redemption_rules",
    sa.column("id", sa.String),
    sa.column("description", sa.String),
    sa.column("cost_points", sa.Integer),
    sa.column("benefit_description", sa.String),
    sa.column("duration_days", sa.Integer),
)

BONUS_COLUMNS = ("id", "description", "points", "frequency", "condition_notes")
REDEMPTION_COLUMNS = (
    "id",
    "description",
    "cost_points",
    "benefit_description",
    "duration_days",
)

# Section 3 of the specification. The ids are copied from app.models.BonusRuleId, so the
# migration never changes.
BONUS_RULES = [
    # B1-B6 are awarded by PointsService; the others are kept here for later.
    ("upload_document", "Upload a document (PDF, DOCX, XLSX)", 10, "per_action",
     "A new file, not a duplicate"),
    ("upload_media", "Upload a media file (JPG, PNG, MP4)", 3, "per_action",
     "A new file, not a duplicate"),
    ("first_upload", "First file ever uploaded", 50, "once", "Onboarding"),
    ("daily_login", "Daily sign-in", 5, "daily", "Any sign-in"),
    ("login_streak_7", "Seven days of sign-ins in a row", 25, "per_action",
     "On the 7th day, on top of the daily sign-in"),
    ("dedup_enabled", "Turn on deduplication", 15, "once", "When turned on"),
    ("duplicate_removed", "The system finds and removes a duplicate", 5, "per_action",
     "Deduplication turned on"),
    ("manual_cleanup", "Delete files manually", 2, "per_action",
     "2 points for every 10 MB freed, at least 10 MB"),
    ("shared_bucket", "Create a bucket shared with a friend", 20, "per_action",
     "The bucket has at least 2 members"),
    ("referral", "Valid referral (friend registered and uploaded a file)", 100,
     "per_action", "Both users get the bonus"),
    ("profile_completed", "Complete the profile (verified e-mail, avatar, bio)", 30,
     "once", "All the fields filled in"),
    ("storage_milestone", "Storage milestone (50 MB, 100 MB, 250 MB)", 20,
     "per_threshold", "Once for each milestone"),
    ("file_organized", "Move a file to a folder within 24 hours of the upload", 3,
     "per_action", "Moved within 24 hours"),
    ("public_link", "Create a public link to a file", 5, "per_action",
     "The first share of the file"),
    ("public_link_views", "A public link opened 10 times", 10, "per_threshold",
     "For every 10 views"),
]  # fmt: skip

# Section 4 of the specification. NULL duration: the reward does not expire.
REDEMPTION_RULES = [
    ("storage_5gb", "Temporary +5 GB", 100, "5 GB more storage", 7),
    ("storage_20gb", "Temporary +20 GB", 300, "20 GB more storage", 30),
    ("extra_shared_bucket", "One more shared bucket", 200,
     "One more bucket with members", None),
    ("standard_discount", "50% off the Standard plan", 500,
     "Half price on the next Standard payment", 30),
    ("premium_discount", "25% off the Premium plan", 800,
     "25% off the next Premium payment", 30),
    ("public_sharing", "Public links on a Free account", 150,
     "Public links can be created", 30),
    ("larger_files", "Larger single files (+500 MB)", 250,
     "Files up to 500 MB larger, for 5 uploads", None),
]  # fmt: skip


def upgrade() -> None:
    op.bulk_insert(
        bonus_rules_table,
        [dict(zip(BONUS_COLUMNS, row, strict=True)) for row in BONUS_RULES],
    )
    op.bulk_insert(
        redemption_rules_table,
        [dict(zip(REDEMPTION_COLUMNS, row, strict=True)) for row in REDEMPTION_RULES],
    )


def downgrade() -> None:
    op.execute(
        redemption_rules_table.delete().where(
            redemption_rules_table.c.id.in_([row[0] for row in REDEMPTION_RULES])
        )
    )
    op.execute(
        bonus_rules_table.delete().where(
            bonus_rules_table.c.id.in_([row[0] for row in BONUS_RULES])
        )
    )
