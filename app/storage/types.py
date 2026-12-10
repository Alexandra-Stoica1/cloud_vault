from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class PresignedUpload:
    """A form the browser POSTs to `url`: every field first, then the file in a "file" field."""

    url: str
    fields: dict[str, str]
    expires_at: datetime


@dataclass(frozen=True)
class PresignedDownload:
    url: str
    expires_at: datetime
    inline: bool  # True: the browser shows the file; False: it downloads it


@dataclass(frozen=True)
class ObjectInfo:
    size_bytes: int
    content_type: str | None
