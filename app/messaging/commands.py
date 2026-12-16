import uuid

from pydantic import BaseModel, ConfigDict

from app.events.tier_events import TierChanges

PLAN_EMAILS_QUEUE = "emails.plan-changed"


class SendPlanChangedEmail(BaseModel):
    """Tell one user what changed in their plan. Carries everything the e-mail needs, so
    the worker does not read the database."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    email: str
    username: str
    tier_type: str
    changes: TierChanges
