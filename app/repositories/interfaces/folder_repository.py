import uuid
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from app.models import Folder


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
