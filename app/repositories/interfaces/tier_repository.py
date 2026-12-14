import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol, runtime_checkable

from app.models import Tier


@runtime_checkable
class TierRepositoryProtocol(Protocol):
    def get_all(self) -> Sequence[Tier]: ...

    def get_by_id(self, tier_id: uuid.UUID) -> Tier | None: ...

    def get_by_type(self, tier_type: str) -> Tier | None: ...

    def add(
        self,
        tier_type: str,
        storage_limit_bytes: int,
        price_ron: Decimal,
        max_file_size_bytes: int,
        max_shared_buckets: int | None = None,
        description: str | None = None,
    ) -> Tier: ...

    def update(
        self,
        tier: Tier,
        tier_type: str,
        storage_limit_bytes: int,
        price_ron: Decimal,
        max_file_size_bytes: int,
        max_shared_buckets: int | None,
        description: str | None,
    ) -> Tier: ...

    def count_references(self, tier_id: uuid.UUID) -> int: ...

    def delete(self, tier: Tier) -> None: ...
