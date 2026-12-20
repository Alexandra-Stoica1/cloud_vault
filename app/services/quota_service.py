import uuid
from datetime import UTC, datetime

from app.core.formatting import format_size
from app.models import Bucket, RedemptionRuleId, Tier, User
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
    PointsRepositoryProtocol,
    UserRepositoryProtocol,
)
from app.services.exceptions import BusinessRuleError
from app.services.file_rules import PENDING_UPLOAD_TTL
from app.services.reward_rules import STORAGE_REWARD_BYTES


class QuotaService:
    def __init__(
        self,
        buckets: BucketRepositoryProtocol,
        files: FileRepositoryProtocol,
        points: PointsRepositoryProtocol,
        users: UserRepositoryProtocol,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.buckets = buckets
        self.files = files
        self.points = points
        self.users = users

    def storage_limit(self, user: User, tier: Tier | None = None) -> int:
        """Bytes the buckets the user owns may hold: the plan's storage plus the storage
        rewards that did not expire. `tier` replaces the user's plan, to check a plan
        change."""
        tier = tier if tier is not None else user.tier
        return tier.storage_limit_bytes + self.reward_storage(user.id)

    def shared_bucket_limit(self, user: User, tier: Tier | None = None) -> int | None:
        """Shared buckets the user may own: the plan's limit plus the extra shared
        buckets bought with points. None = unlimited."""
        tier = tier if tier is not None else user.tier
        if tier.max_shared_buckets is None:
            return None
        return tier.max_shared_buckets + self.reward_shared_buckets(user.id)

    def reward_storage(self, user_id: uuid.UUID) -> int:
        """Bytes added by the storage rewards that did not expire."""
        rewards = self.points.list_active_redemptions(
            user_id, STORAGE_REWARD_BYTES, datetime.now(UTC)
        )
        return sum(STORAGE_REWARD_BYTES[reward.reward_type] for reward in rewards)

    def reward_shared_buckets(self, user_id: uuid.UUID) -> int:
        """Extra shared buckets bought with points (they do not expire)."""
        rewards = self.points.list_active_redemptions(
            user_id, [RedemptionRuleId.EXTRA_SHARED_BUCKET], datetime.now(UTC)
        )
        return len(rewards)

    def used_bytes(self, user_id: uuid.UUID) -> int:
        """Storage that counts toward the limit: the confirmed files of every bucket the
        user owns, personal and shared."""
        return self.buckets.used_bytes_by_owner(user_id)

    def shared_buckets(self, user_id: uuid.UUID) -> int:
        return self.buckets.count_shared_by_owner(user_id)

    def check_upload(self, bucket: Bucket, size_bytes: int) -> None:
        """A new file must fit in the owner's storage. Personal and shared buckets count
        the same, whoever uploads the file, and uploads not confirmed yet keep their
        space.

        The owner's row stays locked until the caller commits the pending file, so
        parallel uploads are checked one after the other and cannot exceed the limit
        together."""
        owner = bucket.owner
        self.users.lock(owner.id)
        limit = self.storage_limit(owner)
        since = datetime.now(UTC) - PENDING_UPLOAD_TTL
        used = self.used_bytes(owner.id) + self.files.pending_bytes_by_owner(
            owner.id, since
        )
        if used + size_bytes > limit:
            free = max(limit - used, 0)
            raise BusinessRuleError(
                f"Not enough storage: {owner.username} has {format_size(free)} free "
                f"of {format_size(limit)} ('{owner.tier.type}' tier)."
            )

    def check_new_shared_bucket(self, owner: User) -> None:
        """The owner's plan, with the extra shared buckets bought with points, must
        allow one more shared bucket."""
        limit = self.shared_bucket_limit(owner)
        if limit is None:
            return
        if self.shared_buckets(owner.id) >= limit:
            if limit == 0:
                raise BusinessRuleError(
                    f"The '{owner.tier.type}' tier does not allow shared buckets."
                )
            raise BusinessRuleError(
                f"You can own at most {limit} shared bucket(s) on the "
                f"'{owner.tier.type}' tier."
            )

    def check_plan_fits(self, user: User, tier: Tier) -> None:
        """A smaller plan, with the user's rewards, must still hold what the user
        already has."""
        used = self.used_bytes(user.id)
        limit = self.storage_limit(user, tier)
        if used > limit:
            # The difference is shown too: rounded sizes alone can look equal.
            raise BusinessRuleError(
                f"You use {format_size(used)}, which is {format_size(used - limit)} "
                f"more than the {format_size(limit)} you would have on the "
                f"'{tier.type}' plan. Delete some files first."
            )
        shared_limit = self.shared_bucket_limit(user, tier)
        if shared_limit is not None:
            shared = self.shared_buckets(user.id)
            if shared > shared_limit:
                raise BusinessRuleError(
                    f"You own {shared} shared bucket(s); on the '{tier.type}' plan you "
                    f"could own {shared_limit}. Delete some of them first."
                )
