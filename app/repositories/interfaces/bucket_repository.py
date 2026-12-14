import uuid
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from app.models import Bucket


@runtime_checkable
class BucketRepositoryProtocol(Protocol):
    def get_all(self) -> Sequence[Bucket]: ...

    def get_by_id(self, bucket_id: uuid.UUID) -> Bucket | None: ...

    def get_by_owner_and_name(
        self, owner_id: uuid.UUID, name: str
    ) -> Bucket | None: ...

    def get_accessible_by_user(self, user_id: uuid.UUID) -> Sequence[Bucket]: ...

    def count_shared_by_owner(self, owner_id: uuid.UUID) -> int: ...

    def count_contents(self, bucket_id: uuid.UUID) -> tuple[int, int]: ...

    def used_bytes_by_owner(self, owner_id: uuid.UUID) -> int: ...

    def add_used_bytes(self, bucket_id: uuid.UUID, size_bytes: int) -> None: ...

    def add(
        self,
        name: str,
        owner_id: uuid.UUID,
        description: str | None = None,
        is_shared: bool = False,
    ) -> Bucket: ...

    def update(self, bucket: Bucket, name: str, description: str | None) -> Bucket: ...

    def delete(self, bucket: Bucket) -> None: ...
