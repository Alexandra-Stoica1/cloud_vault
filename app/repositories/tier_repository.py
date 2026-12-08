import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Subscription, Tier, Transaction, User


class TierRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_all(self) -> Sequence[Tier]:
        return self.session.scalars(select(Tier).order_by(Tier.price_ron)).all()

    def get_by_id(self, tier_id: uuid.UUID) -> Tier | None:
        return self.session.get(Tier, tier_id)

    def get_by_type(self, tier_type: str) -> Tier | None:
        """The tier with the given code, e.g. "free"."""
        return self.session.scalar(select(Tier).where(Tier.type == tier_type))

    def add(
        self,
        tier_type: str,
        storage_limit_bytes: int,
        price_ron: Decimal,
        max_file_size_bytes: int,
        max_shared_buckets: int | None = None,
        description: str | None = None,
    ) -> Tier:
        tier = Tier(
            type=tier_type,
            storage_limit_bytes=storage_limit_bytes,
            price_ron=price_ron,
            max_file_size_bytes=max_file_size_bytes,
            max_shared_buckets=max_shared_buckets,
            description=description,
        )
        self.session.add(tier)
        self.session.flush()
        return tier

    def update(
        self,
        tier: Tier,
        tier_type: str,
        storage_limit_bytes: int,
        price_ron: Decimal,
        max_file_size_bytes: int,
        max_shared_buckets: int | None,
        description: str | None,
    ) -> Tier:
        tier.type = tier_type
        tier.storage_limit_bytes = storage_limit_bytes
        tier.price_ron = price_ron
        tier.max_file_size_bytes = max_file_size_bytes
        tier.max_shared_buckets = max_shared_buckets
        tier.description = description
        self.session.flush()
        return tier

    def count_references(self, tier_id: uuid.UUID) -> int:
        """Rows that point to the tier (users, also soft-deleted ones, subscriptions and
        transactions). The database refuses to delete a tier while any exist."""
        total = 0
        for column in (
            User.tier_id,
            Subscription.tier_id,
            Transaction.tier_purchased_id,
        ):
            stmt = select(func.count()).where(column == tier_id)
            total += self.session.scalar(stmt) or 0
        return total

    def delete(self, tier: Tier) -> None:
        self.session.delete(tier)
        self.session.flush()
