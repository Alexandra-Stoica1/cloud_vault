import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.models import File, FileStatus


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
