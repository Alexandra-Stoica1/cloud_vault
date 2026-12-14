import uuid
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.models import Subscription


@runtime_checkable
class SubscriptionRepositoryProtocol(Protocol):
    def get_active(self, user_id: uuid.UUID) -> Subscription | None: ...

    def add(
        self, user_id: uuid.UUID, tier_id: uuid.UUID, expires_at: datetime
    ) -> Subscription: ...

    def deactivate(self, subscription: Subscription) -> None: ...
