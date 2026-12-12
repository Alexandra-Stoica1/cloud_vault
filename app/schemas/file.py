import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import File
from app.schemas.folder import RESERVED_NAMES


class FileNameRequest(BaseModel):
    """Base of the requests that set a file name: the same rules everywhere."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    filename: str = Field(min_length=1, max_length=255)

    @field_validator("filename")
    @classmethod
    def check_filename(cls, filename: str) -> str:
        if (
            filename in RESERVED_NAMES
            or "/" in filename
            or "\\" in filename
            or filename.endswith(".")
        ):
            raise ValueError(
                "The name cannot be '.' or '..', end with '.' or contain '/' or '\\'."
            )
        return filename


class FileUploadRequest(FileNameRequest):
    """Step 1 of an upload: the file the browser is about to send."""

    size_bytes: int = Field(ge=0)
    # File.type from the browser; empty when the browser does not know the type.
    content_type: str | None = Field(
        default=None, max_length=255, pattern=r"^[\w.+-]+/[\w.+-]+$"
    )
    folder_id: uuid.UUID | None = None  # null = bucket root

    @field_validator("content_type", mode="before")
    @classmethod
    def empty_content_type(cls, content_type: str | None) -> str | None:
        if isinstance(content_type, str):
            content_type = content_type.strip().lower()
        return content_type or None


class FileUpdateRequest(FileNameRequest):
    """PUT body. Both fields are always sent: folder_id null = bucket root."""

    folder_id: uuid.UUID | None


class FileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bucket_id: uuid.UUID
    folder_id: uuid.UUID | None
    uploader_id: uuid.UUID | None
    filename: str
    size_bytes: int
    mime_type: str | None
    # Same content as another file of the uploader: it reuses that file's stored object.
    is_duplicate: bool
    status: str
    created_at: datetime


class PresignedUploadResponse(BaseModel):
    """POST every field to url as multipart/form-data, then the file last, as "file"."""

    model_config = ConfigDict(from_attributes=True)

    url: str
    fields: dict[str, str]
    expires_at: datetime


class FileUploadResponse(BaseModel):
    file: FileResponse
    upload: PresignedUploadResponse


class FileViewModel(BaseModel):
    """File data shown in the views and re-rendered in the forms after a validation error."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID | None = None
    filename: str = ""
    file_key: str = ""
    size_bytes: int = 0
    mime_type: str | None = None
    content_hash: str | None = None
    is_duplicate: bool = False
    is_public: bool = False
    status: str = ""
    created_at: datetime | None = None

    bucket_id: uuid.UUID | None = None
    folder_id: uuid.UUID | None = None
    uploader_id: uuid.UUID | None = None

    bucket_name: str = ""
    bucket_owner_username: str = ""
    folder_name: str | None = None
    uploader_username: str | None = None

    @classmethod
    def from_entity(cls, file: File) -> "FileViewModel":
        return cls(
            id=file.id,
            filename=file.filename,
            file_key=file.file_key,
            size_bytes=file.size_bytes,
            mime_type=file.mime_type,
            content_hash=file.content_hash,
            is_duplicate=file.is_duplicate,
            is_public=file.is_public,
            status=file.status,
            created_at=file.created_at,
            bucket_id=file.bucket_id,
            folder_id=file.folder_id,
            uploader_id=file.uploader_id,
            bucket_name=file.bucket.name,
            bucket_owner_username=file.bucket.owner.username,
            folder_name=file.folder.name if file.folder else None,
            # The uploader is not always the bucket owner (shared buckets).
            # NULL when the uploader's account was deleted.
            uploader_username=file.uploader.username if file.uploader else None,
        )


class PresignedDownloadResponse(BaseModel):
    """Use url before expires_at. inline true: it can be shown in the page (<img>, <video>,
    <audio>, <iframe> for PDF); false: opening it downloads the file under its name."""

    model_config = ConfigDict(from_attributes=True)

    url: str
    expires_at: datetime
    inline: bool
