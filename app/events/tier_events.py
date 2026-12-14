import uuid
from dataclasses import dataclass, field

# Field name -> {"old": value, "new": value}. Plain values only (the price as a string),
# so an event can also be written to JSON: in the audit log or, later, to a message broker.
type TierChanges = dict[str, dict[str, str | int | None]]


@dataclass(frozen=True)
class TierCreated:
    tier_id: uuid.UUID
    tier_type: str
    changed_by: uuid.UUID | None = None  # the admin; None when not made through the API


@dataclass(frozen=True)
class TierUpdated:
    tier_id: uuid.UUID
    tier_type: str
    changes: TierChanges = field(default_factory=dict)
    changed_by: uuid.UUID | None = None


@dataclass(frozen=True)
class TierDeleted:
    tier_id: uuid.UUID
    tier_type: str
    changed_by: uuid.UUID | None = None


type TierEvent = TierCreated | TierUpdated | TierDeleted
