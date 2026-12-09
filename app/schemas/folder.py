import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

RESERVED_NAMES = {".", ".."}


class FolderRequest(BaseModel):
    """POST and PUT body. Both fields are always sent: parent_id null = bucket root."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    parent_id: uuid.UUID | None

    @field_validator("name")
    @classmethod
    def check_name(cls, name: str) -> str:
        if name in RESERVED_NAMES or "/" in name or "\\" in name:
            raise ValueError("The name cannot be '.' or '..' or contain '/' or '\\'.")
        return name


class FolderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bucket_id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    created_by: uuid.UUID | None
    created_at: datetime
