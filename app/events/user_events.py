import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class UserLoggedIn:
    """The user signed in, or the client renewed the session with a refresh token: both
    mean the user used the application on that day."""

    user_id: uuid.UUID
    logged_in_at: datetime  # with a time zone


@dataclass(frozen=True)
class DedupEnabled:
    """The user turned deduplication on (published only when it was off)."""

    user_id: uuid.UUID
