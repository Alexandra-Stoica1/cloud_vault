import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Subscription


class SubscriptionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_active(self, user_id: uuid.UUID) -> Subscription | None:
        """The user's active subscription with its tier. At most one exists
        (the partial unique index uq_subscriptions_user_id_active)."""
        stmt = (
            select(Subscription)
            .where(Subscription.user_id == user_id, Subscription.is_active.is_(True))
            .options(joinedload(Subscription.tier))
        )
        return self.session.scalar(stmt)

    def add(
        self, user_id: uuid.UUID, tier_id: uuid.UUID, expires_at: datetime
    ) -> Subscription:
        """A new active subscription, starting now."""
        subscription = Subscription(
            user_id=user_id, tier_id=tier_id, expires_at=expires_at
        )
        self.session.add(subscription)
        self.session.flush()
        return subscription

    def deactivate(self, subscription: Subscription) -> None:
        """Kept as history; flushed at once, so a new active one can be added after it."""
        subscription.is_active = False
        self.session.flush()
