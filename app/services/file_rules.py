import uuid
from datetime import timedelta
from pathlib import PurePath
from typing import NoReturn

from sqlalchemy.exc import IntegrityError

from app.repositories.interfaces import FolderRepositoryProtocol, UnitOfWork
from app.services.exceptions import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ServiceError,
)

FILE_NOT_FOUND = "File not found."
BUCKET_NOT_FOUND = "The selected bucket does not exist."
UPLOADER_NOT_FOUND = "The selected uploader does not exist."
FOLDER_NOT_FOUND = "The selected folder does not exist."
FOLDER_OUTSIDE_BUCKET = "The selected folder does not belong to this bucket."
NEGATIVE_SIZE = "The size cannot be negative."
NAME_TAKEN = "A file with this name already exists here."
BLOCKED_TYPE = "Executable files and scripts cannot be uploaded."

# How long an unconfirmed upload keeps its space. After it MinIO deletes the object
# (the lifecycle rule in docker/minio/init.sh), so the upload can no longer be confirmed.
PENDING_UPLOAD_TTL = timedelta(days=1)

# Files that run when they are opened. Checked again on confirm, from the content itself.
BLOCKED_EXTENSIONS = frozenset(
    {
        ".apk", ".bat", ".cmd", ".com", ".cpl", ".dll", ".exe", ".hta",
        ".jar", ".msi", ".pif", ".ps1", ".scr", ".vbe", ".vbs", ".wsf",
    }
)  # fmt: skip

# Database constraint name -> error raised when a check passed but the insert still failed
# (e.g. the bucket was deleted by another request in the meantime).
CONSTRAINT_ERRORS: dict[str, tuple[type[ServiceError], str]] = {
    "fk_files_bucket_id_buckets": (NotFoundError, BUCKET_NOT_FOUND),
    "fk_files_uploader_id_users": (NotFoundError, UPLOADER_NOT_FOUND),
    "fk_files_folder_id_folders": (BusinessRuleError, FOLDER_OUTSIDE_BUCKET),
    "ck_files_size_bytes_non_negative": (BusinessRuleError, NEGATIVE_SIZE),
    "uq_files_bucket_id_folder_id_filename": (ConflictError, NAME_TAKEN),
}
DEFAULT_ERROR = (BusinessRuleError, "The file could not be saved.")


def check_name(filename: str) -> None:
    """Executables and scripts are refused by their extension."""
    if PurePath(filename).suffix.lower() in BLOCKED_EXTENSIONS:
        raise BusinessRuleError(BLOCKED_TYPE)


def check_folder(
    folders: FolderRepositoryProtocol,
    folder_id: uuid.UUID | None,
    bucket_id: uuid.UUID,
) -> None:
    """The folder exists and belongs to the bucket; None is the bucket root."""
    if folder_id is None:
        return
    folder = folders.get_by_id(folder_id)
    if folder is None:
        raise NotFoundError(FOLDER_NOT_FOUND)
    if folder.bucket_id != bucket_id:
        raise BusinessRuleError(FOLDER_OUTSIDE_BUCKET)


def raise_integrity_error(session: UnitOfWork, error: IntegrityError) -> NoReturn:
    """Turns a failed insert or update into the matching service error."""
    session.rollback()
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    error_class, message = CONSTRAINT_ERRORS.get(constraint, DEFAULT_ERROR)
    raise error_class(message) from error
