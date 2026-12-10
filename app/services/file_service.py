import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from typing import NoReturn

from sqlalchemy.exc import IntegrityError

from app.core.formatting import format_size
from app.models import Bucket, File, FileStatus, Folder, User
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
    FolderRepositoryProtocol,
    UnitOfWork,
    UserRepositoryProtocol,
)
from app.services.bucket_service import BucketService
from app.services.exceptions import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceError,
)
from app.storage import ObjectStorageProtocol, PresignedUpload

logger = logging.getLogger(__name__)

FILE_NOT_FOUND = "File not found."
BUCKET_NOT_FOUND = "The selected bucket does not exist."
UPLOADER_NOT_FOUND = "The selected uploader does not exist."
FOLDER_NOT_FOUND = "The selected folder does not exist."
FOLDER_OUTSIDE_BUCKET = "The selected folder does not belong to this bucket."
NEGATIVE_SIZE = "The size cannot be negative."
NAME_TAKEN = "A file with this name already exists here."
BLOCKED_TYPE = "Executable files and scripts cannot be uploaded."

DEFAULT_CONTENT_TYPE = "application/octet-stream"
# Files that run when they are opened. Checked again on confirm, from the content itself.
BLOCKED_EXTENSIONS = frozenset(
    {
        ".apk", ".bat", ".cmd", ".com", ".cpl", ".dll", ".exe", ".hta",
        ".jar", ".msi", ".pif", ".ps1", ".scr", ".vbe", ".vbs", ".wsf",
    }
)  # fmt: skip
# How long an unconfirmed upload keeps its space. After it MinIO deletes the object
# (the lifecycle rule in docker/minio/init.sh), so the upload can no longer be confirmed.
PENDING_UPLOAD_TTL = timedelta(days=1)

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


def build_file_key(file_id: uuid.UUID) -> str:
    """Object key of a confirmed file. Built from the id only: renaming or moving the file
    never moves its object, and two files with the same name never collide."""
    return f"files/{file_id}"


def build_upload_key(file_id: uuid.UUID) -> str:
    """Where the browser uploads the file; it is copied to its file_key on confirm."""
    return f"uploads/{file_id}"


@dataclass(frozen=True)
class StartedUpload:
    file: File
    upload: PresignedUpload


class FileService:
    def __init__(
        self,
        session: UnitOfWork,
        files: FileRepositoryProtocol,
        buckets: BucketRepositoryProtocol,
        folders: FolderRepositoryProtocol,
        users: UserRepositoryProtocol,
        bucket_service: BucketService,
        storage: ObjectStorageProtocol,
        max_upload_bytes: int,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.session = session
        self.files = files
        self.buckets = buckets
        self.folders = folders
        self.users = users
        self.bucket_service = bucket_service
        self.storage = storage
        self.max_upload_bytes = max_upload_bytes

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

    def start_upload(
        self,
        bucket_id: uuid.UUID,
        user: User,
        filename: str,
        size_bytes: int,
        content_type: str | None,
        folder_id: uuid.UUID | None,
    ) -> StartedUpload:
        """Step 1 of an upload: save the file as pending and sign the form the browser
        uploads it with. The upload is checked, and the file becomes ready, on confirm."""
        bucket = self.bucket_service.get_accessible(bucket_id, user.id)
        if PurePath(filename).suffix.lower() in BLOCKED_EXTENSIONS:
            raise BusinessRuleError(BLOCKED_TYPE)
        limit = min(user.tier.max_file_size_bytes, self.max_upload_bytes)
        if size_bytes > limit:
            raise BusinessRuleError(
                f"The file is larger than the {format_size(limit)} limit."
            )
        self._check_folder(folder_id, bucket_id)
        if self.files.get_ready_by_name(bucket_id, folder_id, filename) is not None:
            raise ConflictError(NAME_TAKEN)
        self._check_quota(bucket, size_bytes)

        file_id = uuid.uuid4()
        content_type = content_type or DEFAULT_CONTENT_TYPE
        # Signing is done locally, before the row is saved: if it fails nothing is stored.
        upload = self.storage.presign_upload(
            build_upload_key(file_id), size_bytes=size_bytes, content_type=content_type
        )
        try:
            file = self.files.add(
                file_id=file_id,
                file_key=build_file_key(file_id),
                filename=filename,
                size_bytes=size_bytes,
                bucket_id=bucket_id,
                uploader_id=user.id,
                # What the browser declared; replaced on confirm by the detected type.
                mime_type=content_type,
                folder_id=folder_id,
                status=FileStatus.PENDING,
            )
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(file)
        logger.info(
            "Upload of file %s (%d bytes) started in bucket %s by user %s",
            file.id,
            size_bytes,
            bucket_id,
            user.id,
        )
        return StartedUpload(file=file, upload=upload)

    def create(
        self,
        bucket_id: uuid.UUID,
        uploader_id: uuid.UUID,
        filename: str,
        size_bytes: int,
        mime_type: str | None = None,
        folder_id: uuid.UUID | None = None,
        is_public: bool = False,
    ) -> File:
        """Save the file metadata and add its size to the bucket, in one transaction."""
        bucket = self.buckets.get_by_id(bucket_id)
        if bucket is None:
            raise NotFoundError(BUCKET_NOT_FOUND)
        uploader = self.users.get_by_id(uploader_id)
        if uploader is None:
            raise NotFoundError(UPLOADER_NOT_FOUND)
        self._check_upload(bucket, uploader, size_bytes)
        self._check_folder(folder_id, bucket_id)

        file_id = uuid.uuid4()
        try:
            file = self.files.add(
                file_id=file_id,
                file_key=build_file_key(file_id),
                filename=filename,
                size_bytes=size_bytes,
                bucket_id=bucket_id,
                uploader_id=uploader_id,
                mime_type=mime_type,
                folder_id=folder_id,
                is_public=is_public,
            )
            self.buckets.add_used_bytes(bucket_id, size_bytes)
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(file)
        logger.info(
            "File %s (%d bytes) uploaded to bucket %s by user %s",
            file.id,
            size_bytes,
            bucket_id,
            uploader_id,
        )
        return file

    def update(
        self,
        file_id: uuid.UUID,
        filename: str,
        folder_id: uuid.UUID | None,
        is_public: bool,
    ) -> File:
        """Rename, move to another folder of the same bucket, or change visibility.
        Bucket, uploader and size are fixed after upload.
        """
        file = self.get(file_id)
        self._check_folder(folder_id, file.bucket_id)
        try:
            self.files.update(
                file, filename=filename, folder_id=folder_id, is_public=is_public
            )
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(file)
        logger.info("File %s updated", file.id)
        return file

    def _check_upload(self, bucket: Bucket, uploader: User, size_bytes: int) -> None:
        # Personal bucket: only the owner. Shared bucket: the owner and the members.
        allowed_ids = {bucket.owner_id} | {member.user_id for member in bucket.members}
        if uploader.id not in allowed_ids:
            raise PermissionDeniedError(
                f"{uploader.username} has no access to the bucket '{bucket.name}'."
            )

        if size_bytes < 0:
            raise BusinessRuleError(NEGATIVE_SIZE)
        max_file_size = uploader.tier.max_file_size_bytes
        if size_bytes > max_file_size:
            raise BusinessRuleError(
                f"The file is larger than the {format_size(max_file_size)} limit "
                f"of the '{uploader.tier.type}' tier."
            )
        self._check_quota(bucket, size_bytes)

    def _check_quota(self, bucket: Bucket, size_bytes: int) -> None:
        """Only personal buckets count toward the owner's storage quota. Uploads not
        confirmed yet keep their space, so parallel uploads cannot exceed it together."""
        if bucket.is_shared:
            return
        owner = bucket.owner
        limit = owner.tier.storage_limit_bytes
        since = datetime.now(UTC) - PENDING_UPLOAD_TTL
        used = self.buckets.used_bytes_by_owner(
            owner.id
        ) + self.files.pending_bytes_by_owner(owner.id, since)
        if used + size_bytes > limit:
            free = max(limit - used, 0)
            raise BusinessRuleError(
                f"Not enough storage: {owner.username} has {format_size(free)} free "
                f"of {format_size(limit)} ('{owner.tier.type}' tier)."
            )

    def _check_folder(self, folder_id: uuid.UUID | None, bucket_id: uuid.UUID) -> None:
        if folder_id is None:  # bucket root
            return
        folder = self.folders.get_by_id(folder_id)
        if folder is None:
            raise NotFoundError(FOLDER_NOT_FOUND)
        if folder.bucket_id != bucket_id:
            raise BusinessRuleError(FOLDER_OUTSIDE_BUCKET)

    def _raise_integrity_error(self, error: IntegrityError) -> NoReturn:
        self.session.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        error_class, message = CONSTRAINT_ERRORS.get(constraint, DEFAULT_ERROR)
        raise error_class(message) from error
