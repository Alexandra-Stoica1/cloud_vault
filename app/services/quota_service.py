import uuid
from datetime import UTC, datetime

from app.core.formatting import format_size
from app.models import Bucket, Tier, User
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
)
from app.services.exceptions import BusinessRuleError
from app.services.file_rules import PENDING_UPLOAD_TTL


class QuotaService:
    def __init__(
        self, buckets: BucketRepositoryProtocol, files: FileRepositoryProtocol
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.buckets = buckets
        self.files = files

    def storage_limit(self, tier: Tier) -> int:
        """Bytes the personal buckets may hold on this plan."""
        return tier.storage_limit_bytes

    def shared_bucket_limit(self, tier: Tier) -> int | None:
        """Shared buckets the user may own on this plan; None = unlimited."""
        return tier.max_shared_buckets

    def used_bytes(self, user_id: uuid.UUID) -> int:
        """Storage that counts toward the limit: the confirmed files of the personal
        buckets. Shared buckets do not count."""
        return self.buckets.used_bytes_by_owner(user_id)

    def shared_buckets(self, user_id: uuid.UUID) -> int:
        return self.buckets.count_shared_by_owner(user_id)

    def check_upload(self, bucket: Bucket, size_bytes: int) -> None:
        """A new file must fit in the owner's storage. Only personal buckets count, and
        uploads not confirmed yet keep their space, so parallel uploads cannot exceed
        the limit together."""
        if bucket.is_shared:
            return
        owner = bucket.owner
        limit = self.storage_limit(owner.tier)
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
        """The owner's plan must allow one more shared bucket."""
        limit = self.shared_bucket_limit(owner.tier)
        if limit is None:
            return
        if self.shared_buckets(owner.id) >= limit:
            if limit == 0:
                raise BusinessRuleError(
                    f"The '{owner.tier.type}' tier does not allow shared buckets."
                )
            raise BusinessRuleError(
                f"The '{owner.tier.type}' tier allows at most {limit} shared buckets."
            )

    def check_plan_fits(self, user: User, tier: Tier) -> None:
        """A smaller plan must still hold what the user already has."""
        used = self.used_bytes(user.id)
        limit = self.storage_limit(tier)
        if used > limit:
            # The difference is shown too: rounded sizes alone can look equal.
            raise BusinessRuleError(
                f"You use {format_size(used)}, which is {format_size(used - limit)} "
                f"more than the {format_size(limit)} of the '{tier.type}' plan. "
                "Delete some files first."
            )
        shared_limit = self.shared_bucket_limit(tier)
        if shared_limit is not None:
            shared = self.shared_buckets(user.id)
            if shared > shared_limit:
                raise BusinessRuleError(
                    f"You own {shared} shared bucket(s); the '{tier.type}' plan allows "
                    f"{shared_limit}. Delete some of them first."
                )
