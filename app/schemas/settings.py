from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # On: an upload with the same content as one of the user's files reuses its object.
    dedup_enabled: bool
    updated_at: datetime | None  # None while the defaults were never changed


class UserSettingsRequest(BaseModel):
    """PUT body of /api/users/me/settings: the whole settings, every field required."""

    model_config = ConfigDict(extra="forbid")

    dedup_enabled: bool
