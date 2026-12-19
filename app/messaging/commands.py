import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.events.tier_events import TierChanges

PLAN_EMAILS_QUEUE = "emails.plan-changed"
STORAGE_DELETES_QUEUE = "storage.delete-objects"

# The most keys one S3 request deletes, so the worker handles a command in one request.
MAX_KEYS_PER_DELETE = 1000


class SendPlanChangedEmail(BaseModel):
    """Tell one user what changed in their plan. Carries everything the e-mail needs, so
    the worker does not read the database."""

    model_config = ConfigDict(frozen=True)

    user_id: uuid.UUID
    email: str
    username: str
    tier_type: str
    changes: TierChanges


class DeleteStoredObjects(BaseModel):
    """Remove these objects from MinIO. No file row points to them any more, so the
    worker does not read the database; deleting them twice does no harm."""

    model_config = ConfigDict(frozen=True)

    keys: list[str] = Field(min_length=1, max_length=MAX_KEYS_PER_DELETE)
