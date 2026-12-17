from dataclasses import dataclass

from app.models import Subscription, Tier


@dataclass(frozen=True)
class CurrentPlan:
    tier: Tier
    subscription: Subscription | None  # None on the free plan
    used_bytes: int  # personal buckets: the storage that counts toward the limit
    shared_buckets: int
    # The plan's limits plus the rewards bought with points.
    storage_limit_bytes: int
    shared_bucket_limit: int | None  # None = unlimited
