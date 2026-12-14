import logging
import uuid
from collections.abc import Sequence

from app.models import File, FileStatus
from app.repositories.interfaces import FileRepositoryProtocol
from app.storage import STORAGE_UNREACHABLE_ERRORS, ObjectStorageProtocol

logger = logging.getLogger(__name__)


def build_file_key(file_id: uuid.UUID) -> str:
    """Object key of a confirmed file. Built from the id: renaming or moving the file never
    moves its object, and two files with the same name never collide. A duplicate gets the
    key of the file it copies instead."""
    return f"files/{file_id}"


def build_upload_key(file_id: uuid.UUID) -> str:
    """Where an upload lands before it is confirmed; then it is copied to its file_key."""
    return f"uploads/{file_id}"


def stored_key(file: File) -> str:
    """Where the content of the file is now: files/ once confirmed, uploads/ before."""
    if file.status == FileStatus.READY:
        return file.file_key
    return build_upload_key(file.id)


def remove_objects(storage: ObjectStorageProtocol, keys: Sequence[str]) -> None:
    """Delete the objects of files whose rows are already gone. A MinIO failure is only
    logged: it leaves unused objects behind, never listed files without content."""
    if not keys:
        return
    try:
        storage.delete_many(keys)
    except STORAGE_UNREACHABLE_ERRORS as error:
        # Expected while MinIO is down: one line, no traceback. Objects under uploads/
        # are removed later by the MinIO lifecycle rule; the others stay until removed.
        logger.warning(
            "MinIO is not reachable, %d object(s) of deleted files were left: %s (%s)",
            len(keys),
            ", ".join(keys),
            error,
        )
    except Exception:
        logger.exception(
            "%d object(s) of deleted files could not be removed from MinIO: %s",
            len(keys),
            ", ".join(keys),
        )


def remove_unused_objects(
    storage: ObjectStorageProtocol,
    files: FileRepositoryProtocol,
    keys: Sequence[str],
) -> None:
    """Like remove_objects, after the rows were deleted and committed, but objects still
    used by other files are kept: a duplicate shares the object of the file it copies."""
    in_use = files.keys_in_use(keys)
    remove_objects(storage, [key for key in keys if key not in in_use])
