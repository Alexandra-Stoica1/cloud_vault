from collections.abc import Iterator, Sequence
from typing import BinaryIO, Protocol, runtime_checkable

from app.storage.types import ObjectInfo, PresignedDownload, PresignedUpload


@runtime_checkable
class ObjectStorageProtocol(Protocol):
    def check_available(self) -> None:
        """Raises when the storage cannot be reached or its bucket is missing."""
        ...

    def presign_upload(
        self, key: str, *, size_bytes: int, content_type: str
    ) -> PresignedUpload:
        """Lets the browser upload exactly `size_bytes` bytes to `key`; any other size is refused."""
        ...

    def presign_download(
        self,
        key: str,
        *,
        filename: str,
        inline: bool = False,
        content_type: str | None = None,
    ) -> PresignedDownload:
        """A link to `key` under `filename`: downloaded, or shown in the browser when
        `inline`. `content_type` replaces the type stored with the object."""
        ...

    def upload(self, key: str, content: BinaryIO, *, content_type: str) -> None:
        """Uploads `content` from the API itself, not from the browser (admin pages)."""
        ...

    def stat(self, key: str) -> ObjectInfo | None:
        """Size and type of the object, or None when it does not exist."""
        ...

    def read_start(self, key: str, length: int) -> bytes:
        """The first `length` bytes (fewer for a smaller object), e.g. to detect the file type."""
        ...

    def iter_chunks(self, key: str, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
        """The whole object, piece by piece, e.g. to compute its checksum."""
        ...

    def copy(self, source_key: str, target_key: str) -> None: ...

    def delete(self, key: str) -> None:
        """Removes the object; nothing happens when it does not exist."""
        ...

    def delete_many(self, keys: Sequence[str]) -> None:
        """Removes every object in `keys`; missing ones are ignored."""
        ...
