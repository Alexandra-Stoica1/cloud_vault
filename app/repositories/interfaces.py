import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from app.models import (
    Bucket,
    File,
    FileStatus,
    Folder,
    RefreshToken,
    Subscription,
    Tier,
    Transaction,
    User,
    UserSettings,
)


@runtime_checkable
class UnitOfWork(Protocol):
    """Saves or discards the changes of one request (implemented by SQLAlchemy's Session)."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def refresh(self, instance: object) -> None: ...


@runtime_checkable
class UserRepositoryProtocol(Protocol):
    def get_all(self) -> Sequence[User]: ...

    def get_by_id(self, user_id: uuid.UUID) -> User | None: ...

    def get_by_email(self, email: str) -> User | None: ...

    def get_by_username(self, username: str) -> User | None: ...

    def add(
        self,
        email: str,
        username: str,
        password_hash: str,
        tier_id: uuid.UUID,
        referral_code: str,
        bio: str | None = None,
        email_verified: bool = False,
    ) -> User: ...

    def update(
        self,
        user: User,
        email: str,
        username: str,
        tier_id: uuid.UUID,
        bio: str | None,
        email_verified: bool,
    ) -> User: ...

    def set_tier(self, user: User, tier: Tier) -> None: ...

    def update_settings(self, user: User, dedup_enabled: bool) -> UserSettings: ...

    def soft_delete(self, user: User) -> None: ...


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


@runtime_checkable
class RefreshTokenRepositoryProtocol(Protocol):
    def get_by_hash(self, token_hash: str) -> RefreshToken | None: ...

    def add(
        self, user_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> RefreshToken: ...

    def revoke(self, token: RefreshToken) -> None: ...

    def revoke_all_for_user(self, user_id: uuid.UUID) -> None: ...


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


@runtime_checkable
class FileRepositoryProtocol(Protocol):
    def get_all(self) -> Sequence[File]: ...

    def get_by_id(self, file_id: uuid.UUID) -> File | None: ...

    def get_ready_in_folder(
        self, bucket_id: uuid.UUID, folder_id: uuid.UUID | None
    ) -> Sequence[File]: ...

    def get_ready_by_name(
        self, bucket_id: uuid.UUID, folder_id: uuid.UUID | None, filename: str
    ) -> File | None: ...

    def pending_bytes_by_owner(self, owner_id: uuid.UUID, since: datetime) -> int: ...

    def find_ready_copy(
        self, uploader_id: uuid.UUID, content_hash: str, size_bytes: int
    ) -> File | None: ...

    def add(
        self,
        file_id: uuid.UUID,
        file_key: str,
        filename: str,
        size_bytes: int,
        bucket_id: uuid.UUID,
        uploader_id: uuid.UUID,
        mime_type: str | None = None,
        folder_id: uuid.UUID | None = None,
        is_public: bool = False,
        status: str = FileStatus.READY,
    ) -> File: ...

    def mark_ready(
        self,
        file_id: uuid.UUID,
        mime_type: str | None,
        content_hash: str,
        file_key: str,
        original_file_id: uuid.UUID | None = None,
    ) -> bool: ...

    def update(
        self,
        file: File,
        filename: str,
        folder_id: uuid.UUID | None,
        is_public: bool,
    ) -> File: ...

    def delete(self, file: File) -> None: ...

    def get_by_bucket(self, bucket_id: uuid.UUID) -> Sequence[File]: ...

    def get_in_folders(self, folder_ids: Sequence[uuid.UUID]) -> Sequence[File]: ...

    def keys_in_use(self, keys: Sequence[str]) -> set[str]: ...

    def delete_many(self, file_ids: Sequence[uuid.UUID]) -> None: ...


@runtime_checkable
class FolderRepositoryProtocol(Protocol):
    def get_all(self) -> Sequence[Folder]: ...

    def get_by_id(self, folder_id: uuid.UUID) -> Folder | None: ...

    def get_by_bucket(self, bucket_id: uuid.UUID) -> Sequence[Folder]: ...

    def get_by_name(
        self, bucket_id: uuid.UUID, parent_id: uuid.UUID | None, name: str
    ) -> Folder | None: ...

    def add(
        self,
        bucket_id: uuid.UUID,
        parent_id: uuid.UUID | None,
        name: str,
        created_by: uuid.UUID,
    ) -> Folder: ...

    def update(
        self, folder: Folder, name: str, parent_id: uuid.UUID | None
    ) -> Folder: ...

    def delete(self, folder: Folder) -> None: ...


@runtime_checkable
class SubscriptionRepositoryProtocol(Protocol):
    def get_active(self, user_id: uuid.UUID) -> Subscription | None: ...

    def add(
        self, user_id: uuid.UUID, tier_id: uuid.UUID, expires_at: datetime
    ) -> Subscription: ...

    def deactivate(self, subscription: Subscription) -> None: ...


@runtime_checkable
class TransactionRepositoryProtocol(Protocol):
    def get_by_user(self, user_id: uuid.UUID) -> Sequence[Transaction]: ...

    def add(
        self, user_id: uuid.UUID, tier_id: uuid.UUID, amount: Decimal, status: str
    ) -> Transaction: ...
