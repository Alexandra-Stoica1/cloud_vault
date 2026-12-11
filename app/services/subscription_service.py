import logging
from dataclasses import dataclass

from app.models import Subscription, Tier, User
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    SubscriptionRepositoryProtocol,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CurrentPlan:
    tier: Tier
    subscription: Subscription | None  # None on the free plan
    used_bytes: int  # personal buckets: the storage that counts toward the limit
    shared_buckets: int


class SubscriptionService:
    def __init__(
        self,
        subscriptions: SubscriptionRepositoryProtocol,
        buckets: BucketRepositoryProtocol,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.subscriptions = subscriptions
        self.buckets = buckets

    def get_current(self, user: User) -> CurrentPlan:
        """The user's plan, its active subscription and how much of the plan is used."""
        return CurrentPlan(
            tier=user.tier,
            subscription=self.subscriptions.get_active(user.id),
            used_bytes=self.buckets.used_bytes_by_owner(user.id),
            shared_buckets=self.buckets.count_shared_by_owner(user.id),
        )
