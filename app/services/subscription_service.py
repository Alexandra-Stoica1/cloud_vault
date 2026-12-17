import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.models import Subscription, Tier, TierType, TransactionStatus, User
from app.repositories.interfaces import (
    SubscriptionRepositoryProtocol,
    TierRepositoryProtocol,
    TransactionRepositoryProtocol,
    UnitOfWork,
    UserRepositoryProtocol,
)
from app.services.exceptions import ConflictError, NotFoundError
from app.services.quota_service import QuotaService

logger = logging.getLogger(__name__)

SUBSCRIPTION_DAYS = 30
TIER_NOT_FOUND = "The selected plan does not exist."
SAME_PLAN = "You are already on this plan."
PLAN_CHANGED = "Your plan was changed by another request. Try again."
FREE_TIER_MISSING = "The free plan is missing."


@dataclass(frozen=True)
class CurrentPlan:
    tier: Tier
    subscription: Subscription | None  # None on the free plan
    used_bytes: int  # personal buckets: the storage that counts toward the limit
    shared_buckets: int
    # The plan's limits plus the rewards bought with points.
    storage_limit_bytes: int
    shared_bucket_limit: int | None  # None = unlimited


class SubscriptionService:
    def __init__(
        self,
        session: UnitOfWork,
        subscriptions: SubscriptionRepositoryProtocol,
        transactions: TransactionRepositoryProtocol,
        tiers: TierRepositoryProtocol,
        users: UserRepositoryProtocol,
        quota: QuotaService,
    ) -> None:
        self.session = session
        self.subscriptions = subscriptions
        self.transactions = transactions
        self.tiers = tiers
        self.users = users
        self.quota = quota

    def get_current(self, user: User) -> CurrentPlan:
        """The user's plan, its active subscription, how much of it is used, and the
        limits with the rewards bought with points."""
        return CurrentPlan(
            tier=user.tier,
            subscription=self.subscriptions.get_active(user.id),
            used_bytes=self.quota.used_bytes(user.id),
            shared_buckets=self.quota.shared_buckets(user.id),
            storage_limit_bytes=self.quota.storage_limit(user),
            shared_bucket_limit=self.quota.shared_bucket_limit(user),
        )

    def change_plan(self, user: User, tier_id: uuid.UUID) -> CurrentPlan:
        """Move the user to another plan, up or down. A paid plan is bought at once: the
        payment is recorded as a confirmed transaction (there is no payment provider yet)
        and a 30-day subscription starts. The free plan needs neither. A plan whose
        limits are below what the user already uses is refused."""
        tier = self.tiers.get_by_id(tier_id)
        if tier is None:
            raise NotFoundError(TIER_NOT_FOUND)
        if tier.id == user.tier_id:
            raise ConflictError(SAME_PLAN)
        self.quota.check_plan_fits(user, tier)

        old_tier = user.tier.type
        try:
            if tier.price_ron > 0:
                self.transactions.add(
                    user.id,
                    tier.id,
                    amount=tier.price_ron,
                    status=TransactionStatus.CONFIRMED,
                )
            self._switch(user, tier)
            self.session.commit()
        except IntegrityError as error:
            # Another request activated a subscription for the same user meanwhile.
            self.session.rollback()
            raise ConflictError(PLAN_CHANGED) from error
        logger.info(
            "User %s moved from the %s to the %s plan", user.id, old_tier, tier.type
        )
        return self.get_current(user)

    def assign_plan(self, user: User, tier: Tier) -> None:
        """Admin pages: put the user on a plan without a payment. A paid plan gets a
        30-day subscription like a bought one, so users.tier_id and the subscriptions
        always agree; the free plan ends the active subscription. The same limits apply.
        The caller commits."""
        self.quota.check_plan_fits(user, tier)
        self._switch(user, tier)
        logger.info("User %s put on the %s plan by an admin", user.id, tier.type)

    def end_if_expired(self, user: User) -> None:
        """Called at sign-in and when the tokens are refreshed: an expired subscription
        is deactivated and the user goes back to the free plan. The caller commits.
        Files above the free limits are kept, but new uploads are refused until space
        is freed or a plan is bought again."""
        active = self.subscriptions.get_active(user.id)
        if active is None or active.expires_at > datetime.now(UTC):
            return
        self.subscriptions.deactivate(active)
        self.users.set_tier(user, self._free_tier())
        logger.info(
            "Subscription %s of user %s expired: back to the free plan",
            active.id,
            user.id,
        )

    def _switch(self, user: User, tier: Tier) -> None:
        """Close the active subscription (its remaining days are not refunded), start a
        30-day one for a paid plan and update the tier cached on the user."""
        active = self.subscriptions.get_active(user.id)
        if active is not None:
            self.subscriptions.deactivate(active)
        if tier.price_ron > 0:
            self.subscriptions.add(
                user.id,
                tier.id,
                expires_at=datetime.now(UTC) + timedelta(days=SUBSCRIPTION_DAYS),
            )
        self.users.set_tier(user, tier)

    def _free_tier(self) -> Tier:
        tier = self.tiers.get_by_type(TierType.FREE)
        if tier is None:
            raise NotFoundError(FREE_TIER_MISSING)
        return tier
