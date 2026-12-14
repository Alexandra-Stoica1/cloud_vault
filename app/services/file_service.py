import hashlib
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from typing import BinaryIO, NoReturn

import filetype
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
from app.services.file_objects import (
    build_file_key,
    build_upload_key,
    remove_unused_objects,
    stored_key,
)
from app.storage import ObjectStorageProtocol, PresignedDownload, PresignedUpload

logger = logging.getLogger(__name__)

FILE_NOT_FOUND = "File not found."
BUCKET_NOT_FOUND = "The selected bucket does not exist."
UPLOADER_NOT_FOUND = "The selected uploader does not exist."
FOLDER_NOT_FOUND = "The selected folder does not exist."
FOLDER_OUTSIDE_BUCKET = "The selected folder does not belong to this bucket."
NEGATIVE_SIZE = "The size cannot be negative."
NAME_TAKEN = "A file with this name already exists here."
BLOCKED_TYPE = "Executable files and scripts cannot be uploaded."
NOT_UPLOADED = "The file was not uploaded yet."
UPLOAD_EXPIRED = "The upload expired. Start it again."
SIZE_MISMATCH = (
    "The uploaded file does not have the announced size. Start the upload again."
)
NOT_ALLOWED = "Only the bucket owner or the uploader can change this file."

DEFAULT_CONTENT_TYPE = "application/octet-stream"
# Files that run when they are opened. Checked again on confirm, from the content itself.
BLOCKED_EXTENSIONS = frozenset(
    {
        ".apk", ".bat", ".cmd", ".com", ".cpl", ".dll", ".exe", ".hta",
        ".jar", ".msi", ".pif", ".ps1", ".scr", ".vbe", ".vbs", ".wsf",
    }
)  # fmt: skip
# Executables recognised from their content: Windows (PE: exe, dll, scr...) and Linux (ELF).
BLOCKED_MIME_TYPES = frozenset({"application/x-msdownload", "application/x-executable"})
# filetype looks at most at the first 8192 bytes of a file.
SIGNATURE_BYTES = 8192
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

    def list_in_folder(
        self, bucket_id: uuid.UUID, user_id: uuid.UUID, folder_id: uuid.UUID | None
    ) -> Sequence[File]:
        """The confirmed files directly in one folder of the bucket (folder_id None =
        bucket root). 404 if the user has no access to the bucket or the folder does not
        exist; unconfirmed uploads are not listed."""
        self.bucket_service.get_accessible(bucket_id, user_id)
        self._check_folder(folder_id, bucket_id)
        return self.files.get_ready_in_folder(bucket_id, folder_id)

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
        self._check_new_file(bucket, user, filename, size_bytes, folder_id)

        # Signing works without MinIO, so check it first: when it is down the browser
        # could not upload anyway, and the pending file would keep its space for a day.
        self.storage.check_available()

        file_id = uuid.uuid4()
        content_type = content_type or DEFAULT_CONTENT_TYPE
        # Signing is done locally, before the row is saved: if it fails nothing is stored.
        upload = self.storage.presign_upload(
            build_upload_key(file_id), size_bytes=size_bytes, content_type=content_type
        )
        file = self._add_pending(
            file_id, bucket_id, user.id, filename, size_bytes, content_type, folder_id
        )
        logger.info(
            "Upload of file %s (%d bytes) started in bucket %s by user %s",
            file.id,
            size_bytes,
            bucket_id,
            user.id,
        )
        return StartedUpload(file=file, upload=upload)

    def confirm_upload(self, file_id: uuid.UUID, user_id: uuid.UUID) -> File:
        """Last step of an upload, after the browser uploaded the file to MinIO. A file
        that is already ready is returned unchanged, so the client can safely retry."""
        file = self._get_own_upload(file_id, user_id)
        return self._confirm(file)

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

    def create(
        self,
        bucket_id: uuid.UUID,
        uploader_id: uuid.UUID,
        filename: str,
        content: BinaryIO,
        size_bytes: int,
        content_type: str | None = None,
        folder_id: uuid.UUID | None = None,
        is_public: bool = False,
    ) -> File:
        """Admin pages: upload a file on behalf of a user, through the server. It follows
        the same steps as an upload from the API: saved as pending, uploaded to MinIO
        (by the API instead of the browser), then confirmed with the same checks."""
        bucket = self.buckets.get_by_id(bucket_id)
        if bucket is None:
            raise NotFoundError(BUCKET_NOT_FOUND)
        uploader = self.users.get_by_id(uploader_id)
        if uploader is None:
            raise NotFoundError(UPLOADER_NOT_FOUND)
        # Personal bucket: only the owner. Shared bucket: the owner and the members.
        allowed_ids = {bucket.owner_id} | {member.user_id for member in bucket.members}
        if uploader.id not in allowed_ids:
            raise PermissionDeniedError(
                f"{uploader.username} has no access to the bucket '{bucket.name}'."
            )
        self._check_new_file(bucket, uploader, filename, size_bytes, folder_id)

        file_id = uuid.uuid4()
        content_type = content_type or DEFAULT_CONTENT_TYPE
        file = self._add_pending(
            file_id,
            bucket_id,
            uploader_id,
            filename,
            size_bytes,
            content_type,
            folder_id,
            is_public=is_public,
        )
        try:
            self.storage.upload(
                build_upload_key(file_id), content, content_type=content_type
            )
        except Exception:
            # MinIO failed: remove the pending file, so it does not keep its space.
            self.files.delete(file)
            self.session.commit()
            raise
        return self._confirm(file)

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

    def _check_new_file(
        self,
        bucket: Bucket,
        uploader: User,
        filename: str,
        size_bytes: int,
        folder_id: uuid.UUID | None,
    ) -> None:
        """Checks before a file is saved as pending, for the API and the admin pages."""
        if PurePath(filename).suffix.lower() in BLOCKED_EXTENSIONS:
            raise BusinessRuleError(BLOCKED_TYPE)
        limit = min(uploader.tier.max_file_size_bytes, self.max_upload_bytes)
        if size_bytes > limit:
            raise BusinessRuleError(
                f"The file is larger than the {format_size(limit)} limit."
            )
        self._check_folder(folder_id, bucket.id)
        if self.files.get_ready_by_name(bucket.id, folder_id, filename) is not None:
            raise ConflictError(NAME_TAKEN)
        self._check_quota(bucket, size_bytes)

    def _save_changes(
        self,
        file: File,
        filename: str,
        folder_id: uuid.UUID | None,
        is_public: bool,
    ) -> File:
        """Checks and saves a new name, folder and visibility. The object in MinIO stays
        where it is: its key is built from the id only."""
        if PurePath(filename).suffix.lower() in BLOCKED_EXTENSIONS:
            raise BusinessRuleError(BLOCKED_TYPE)
        self._check_folder(folder_id, file.bucket_id)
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
            self._raise_integrity_error(error)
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
        remove_unused_objects(self.storage, self.files, [key])
        logger.info("File %s deleted from bucket %s", file_id, bucket_id)

    def _add_pending(
        self,
        file_id: uuid.UUID,
        bucket_id: uuid.UUID,
        uploader_id: uuid.UUID,
        filename: str,
        size_bytes: int,
        content_type: str,
        folder_id: uuid.UUID | None,
        is_public: bool = False,
    ) -> File:
        try:
            file = self.files.add(
                file_id=file_id,
                file_key=build_file_key(file_id),
                filename=filename,
                size_bytes=size_bytes,
                bucket_id=bucket_id,
                uploader_id=uploader_id,
                # What the uploader declared; replaced on confirm by the detected type.
                mime_type=content_type,
                folder_id=folder_id,
                is_public=is_public,
                status=FileStatus.PENDING,
            )
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(file)
        return file

    def _confirm(self, file: File) -> File:
        """Check the object in uploads/, copy it to the file's key and mark the file
        ready. Used by the API confirm and by the admin upload."""
        if file.status == FileStatus.READY:
            return file
        if file.created_at < datetime.now(UTC) - PENDING_UPLOAD_TTL:
            raise BusinessRuleError(UPLOAD_EXPIRED)

        upload_key = build_upload_key(file.id)
        info = self.storage.stat(upload_key)
        if info is None:
            raise BusinessRuleError(NOT_UPLOADED)
        # The signed form only accepts the announced size; checked again to be sure.
        if info.size_bytes != file.size_bytes:
            self._reject_upload(file, upload_key, SIZE_MISMATCH)
        # The real type comes from the content, not from the name or the browser.
        detected = filetype.guess(self.storage.read_start(upload_key, SIGNATURE_BYTES))
        if detected is not None and detected.mime in BLOCKED_MIME_TYPES:
            self._reject_upload(file, upload_key, BLOCKED_TYPE)
        if (
            self.files.get_ready_by_name(file.bucket_id, file.folder_id, file.filename)
            is not None
        ):
            raise ConflictError(NAME_TAKEN)

        digest = hashlib.sha256()
        for chunk in self.storage.iter_chunks(upload_key):
            digest.update(chunk)
        content_hash = digest.hexdigest()

        # Deduplication: the uploader already has a file with this content, so the new
        # file reuses its object instead of storing a second copy.
        original = self._find_original(file, content_hash)
        file_key = original.file_key if original is not None else file.file_key
        if original is None:
            self.storage.copy(upload_key, file_key)
        try:
            # Formats filetype does not know (e.g. text) keep the declared type.
            confirmed = self.files.mark_ready(
                file.id,
                mime_type=detected.mime if detected is not None else file.mime_type,
                content_hash=content_hash,
                file_key=file_key,
                original_file_id=original.id if original is not None else None,
            )
            # A duplicate still counts with its full size: the quota is what the user
            # sees in the buckets, not what MinIO stores.
            if confirmed:
                self.buckets.add_used_bytes(file.bucket_id, file.size_bytes)
            self.session.commit()
        except IntegrityError as error:
            # Another file with the same name was confirmed in the meantime. A shared
            # object belongs to the original and stays.
            if original is None:
                self.storage.delete(file_key)
            self._raise_integrity_error(error)
        if original is not None and self.storage.stat(file_key) is None:
            # The original was deleted with its object meanwhile: the upload has the same
            # content, so it takes the object's place.
            self.storage.copy(upload_key, file_key)
        self.storage.delete(upload_key)
        self.session.refresh(file)
        if original is not None:
            logger.info(
                "Upload of file %s confirmed in bucket %s for user %s as a duplicate "
                "of file %s",
                file.id,
                file.bucket_id,
                file.uploader_id,
                original.id,
            )
        else:
            logger.info(
                "Upload of file %s (%d bytes) confirmed in bucket %s for user %s",
                file.id,
                file.size_bytes,
                file.bucket_id,
                file.uploader_id,
            )
        return file

    def _find_original(self, file: File, content_hash: str) -> File | None:
        """A ready file with the same content and the same uploader, if the uploader
        turned deduplication on in their settings."""
        uploader = file.uploader
        if (
            uploader is None
            or uploader.settings is None
            or not uploader.settings.dedup_enabled
        ):
            return None
        return self.files.find_ready_copy(uploader.id, content_hash, file.size_bytes)

    def _get_own_upload(self, file_id: uuid.UUID, user_id: uuid.UUID) -> File:
        """The file, if the user uploaded it and still has access to its bucket. 404
        otherwise, so other users do not learn that an unconfirmed upload exists."""
        file = self.files.get_by_id(file_id)
        if file is None or file.uploader_id != user_id:
            raise NotFoundError(FILE_NOT_FOUND)
        try:
            self.bucket_service.get_accessible(file.bucket_id, user_id)
        except NotFoundError:
            raise NotFoundError(FILE_NOT_FOUND) from None
        return file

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

    def _reject_upload(self, file: File, upload_key: str, message: str) -> NoReturn:
        """The uploaded object breaks a rule: remove it and the pending file, so its space
        is freed and the user starts the upload again."""
        self.storage.delete(upload_key)
        self.files.delete(file)
        self.session.commit()
        logger.warning("Upload of file %s rejected: %s", file.id, message)
        raise BusinessRuleError(message)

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
