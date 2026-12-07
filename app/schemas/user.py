import uuid
from datetime import datetime

from pydantic import AliasChoices, AliasPath, BaseModel, ConfigDict, Field

from app.models import TierType

# The tier is shown by its type ("free", "standard", ...). Read from a User object it is
# user.tier.type; built from plain values (e.g. a form) it is the "tier" string itself.
TIER_TYPE = AliasChoices(AliasPath("tier", "type"), "tier")


class UserViewModel(BaseModel):
    """User data shown in the views and re-rendered in the forms after a validation error."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID | None = None
    username: str = ""
    email: str = ""
    bio: str | None = None
    tier: str = Field(default=TierType.FREE, validation_alias=TIER_TYPE)
    email_verified: bool = False
    is_admin: bool = False
    created_at: datetime | None = None
