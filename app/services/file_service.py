import logging
import uuid
from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError

from app.models import File, FileStatus, Folder
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
    FolderRepositoryProtocol,
    UnitOfWork,
)
from app.services.bucket_service import BucketService
from app.services.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from app.services.file_objects import stored_key
from app.services.file_rules import (
    FILE_NOT_FOUND,
    NAME_TAKEN,
    check_folder,
    check_name,
    raise_integrity_error,
)
from app.services.stored_object_remover import StoredObjectRemover
from app.storage import ObjectStorageProtocol, PresignedDownload

logger = logging.getLogger(__name__)

NOT_ALLOWED = "Only the bucket owner or the uploader can change this file."

# Types the browser shows without running any code: images, PDF, video and audio.
# Anything else (HTML, SVG, archives...) is always downloaded.
INLINE_TYPES = frozenset(
    {
        "image/apng", "image/avif", "image/bmp", "image/gif", "image/jpeg",
        "image/png", "image/webp", "image/x-icon",
        "application/pdf",
        "video/mp4", "video/quicktime", "video/webm", "video/x-m4v",
        "audio/aac", "audio/mp4", "audio/mpeg", "audio/ogg", "audio/x-flac",
        "audio/x-wav",
    }
)  # fmt: skip


class FileService:
    """Confirmed files: list, download, rename, move and delete. Uploads are in
    UploadService."""

    def __init__(
        self,
        session: UnitOfWork,
        files: FileRepositoryProtocol,
        buckets: BucketRepositoryProtocol,
        folders: FolderRepositoryProtocol,
        bucket_service: BucketService,
        storage: ObjectStorageProtocol,
        objects: StoredObjectRemover,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.session = session
        self.files = files
        self.buckets = buckets
        self.folders = folders
        self.bucket_service = bucket_service
        self.storage = storage
        self.objects = objects

    def list_all(self) -> Sequence[File]:
        return self.files.get_all()

    def get(self, file_id: uuid.UUID) -> File:
        file = self.files.get_by_id(file_id)
        if file is None:
            raise NotFoundError(FILE_NOT_FOUND)
        return file

    def list_folders(self, bucket_id: uuid.UUID | None = None) -> Sequence[Folder]:
        """Folders of one bucket, or of every bucket when bucket_id is None."""
        if bucket_id is None:
            return self.folders.get_all()
        return self.folders.get_by_bucket(bucket_id)

    def list_in_folder(
        self, bucket_id: uuid.UUID, user_id: uuid.UUID, folder_id: uuid.UUID | None
    ) -> Sequence[File]:
        """The confirmed files directly in one folder of the bucket (folder_id None =
        bucket root). 404 if the user has no access to the bucket or the folder does not
        exist; unconfirmed uploads are not listed."""
        self.bucket_service.get_accessible(bucket_id, user_id)
        check_folder(self.folders, folder_id, bucket_id)
        return self.files.get_ready_in_folder(bucket_id, folder_id)

    def get_download(
        self, file_id: uuid.UUID, user_id: uuid.UUID, inline: bool = False
    ) -> PresignedDownload:
        """A short-lived link to the file under its name. Anyone with access to the bucket
        may use it; unconfirmed uploads cannot be downloaded. With `inline`, images, PDFs,
        video and audio open in the browser; any other type is still downloaded."""
        file = self._get_ready(file_id, user_id)
        inline = inline and file.mime_type in INLINE_TYPES
        download = self.storage.presign_download(
            file.file_key,
            filename=file.filename,
            inline=inline,
            # The type stored in the database (detected on confirm), not the one the
            # browser declared at upload, which MinIO keeps with the object.
            content_type=file.mime_type if inline else None,
        )
        logger.info(
            "%s link for file %s given to user %s",
            "Inline" if inline else "Download",
            file.id,
            user_id,
        )
        return download

    def update_own(
        self,
        file_id: uuid.UUID,
        user_id: uuid.UUID,
        filename: str,
        folder_id: uuid.UUID | None,
    ) -> File:
        """API: rename and/or move a confirmed file (folder_id None = bucket root).
        Allowed for the bucket owner and the uploader, like folders."""
        file = self._get_ready(file_id, user_id)
        if user_id not in (file.bucket.owner_id, file.uploader_id):
            raise PermissionDeniedError(NOT_ALLOWED)
        return self._save_changes(file, filename, folder_id, file.is_public)

    def update(
        self,
        file_id: uuid.UUID,
        filename: str,
        folder_id: uuid.UUID | None,
        is_public: bool,
    ) -> File:
        """Admin pages: rename, move to another folder of the same bucket, or change
        visibility. Bucket, uploader and size are fixed after upload."""
        file = self.get(file_id)
        return self._save_changes(file, filename, folder_id, is_public)

    def delete_own(self, file_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """API: delete a file, or cancel an upload that is not confirmed yet. A confirmed
        file can be deleted by the bucket owner or the uploader; an upload in progress
        only by its uploader (for anyone else it does not exist)."""
        file = self.files.get_by_id(file_id)
        if file is None:
            raise NotFoundError(FILE_NOT_FOUND)
        try:
            self.bucket_service.get_accessible(file.bucket_id, user_id)
        except NotFoundError:
            raise NotFoundError(FILE_NOT_FOUND) from None
        if file.status == FileStatus.PENDING:
            if file.uploader_id != user_id:
                raise NotFoundError(FILE_NOT_FOUND)
        elif user_id not in (file.bucket.owner_id, file.uploader_id):
            raise PermissionDeniedError(NOT_ALLOWED)
        self._delete(file)

    def delete(self, file_id: uuid.UUID) -> None:
        """Admin pages: delete any file."""
        self._delete(self.get(file_id))

    def _save_changes(
        self,
        file: File,
        filename: str,
        folder_id: uuid.UUID | None,
        is_public: bool,
    ) -> File:
        """Checks and saves a new name, folder and visibility. The object in MinIO stays
        where it is: its key is built from the id only."""
        check_name(filename)
        check_folder(self.folders, folder_id, file.bucket_id)
        # Only confirmed files take their name (see the unique index on files).
        if file.status == FileStatus.READY:
            existing = self.files.get_ready_by_name(file.bucket_id, folder_id, filename)
            if existing is not None and existing.id != file.id:
                raise ConflictError(NAME_TAKEN)
        try:
            self.files.update(
                file, filename=filename, folder_id=folder_id, is_public=is_public
            )
            self.session.commit()
        except IntegrityError as error:
            raise_integrity_error(self.session, error)
        self.session.refresh(file)
        logger.info("File %s updated", file.id)
        return file

    def _delete(self, file: File) -> None:
        """Remove the row, give back its space and delete the stored object, unless a
        duplicate still uses it. The row goes first: if MinIO fails afterwards only an
        unused object is left behind, never a listed file without content."""
        # Read before the delete: the deleted object cannot be used after the commit.
        file_id, bucket_id, size_bytes = file.id, file.bucket_id, file.size_bytes
        ready = file.status == FileStatus.READY
        key = stored_key(file)

        self.files.delete(file)
        # Only confirmed files were added to used_bytes.
        if ready:
            self.buckets.add_used_bytes(bucket_id, -size_bytes)
        self.session.commit()
        self.objects.remove_unused([key])
        logger.info("File %s deleted from bucket %s", file_id, bucket_id)

    def _get_ready(self, file_id: uuid.UUID, user_id: uuid.UUID) -> File:
        """A confirmed file in a bucket the user can access. 404 otherwise."""
        file = self.files.get_by_id(file_id)
        if file is None or file.status != FileStatus.READY:
            raise NotFoundError(FILE_NOT_FOUND)
        try:
            self.bucket_service.get_accessible(file.bucket_id, user_id)
        except NotFoundError:
            raise NotFoundError(FILE_NOT_FOUND) from None
        return file
