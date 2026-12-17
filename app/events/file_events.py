import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class FileUploaded:
    file_id: uuid.UUID
    user_id: uuid.UUID
    mime_type: str | None
    content_hash: str
