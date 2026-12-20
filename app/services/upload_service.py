import hashlib
import logging
import uuid
from datetime import UTC, datetime
from typing import BinaryIO, NoReturn

import filetype
from sqlalchemy.exc import IntegrityError

from app.core.formatting import format_size
from app.events import EventPublisherProtocol, FileUploaded
from app.models import Bucket, File, FileStatus, User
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
from app.services.file_objects import build_file_key, build_upload_key
from app.services.file_rules import (
    BLOCKED_TYPE,
    BUCKET_NOT_FOUND,
    FILE_NOT_FOUND,
    NAME_TAKEN,
    PENDING_UPLOAD_TTL,
    UPLOADER_NOT_FOUND,
    check_folder,
    check_name,
    raise_integrity_error,
)
from app.services.quota_service import QuotaService
from app.services.results import StartedUpload
from app.storage import ObjectStorageProtocol

logger = logging.getLogger(__name__)

NOT_UPLOADED = "The file was not uploaded yet."
UPLOAD_EXPIRED = "The upload expired. Start it again."
SIZE_MISMATCH = (
    "The uploaded file does not have the announced size. Start the upload again."
)

DEFAULT_CONTENT_TYPE = "application/octet-stream"
# Executables recognised from their content: Windows (PE: exe, dll, scr...) and Linux (ELF).
BLOCKED_MIME_TYPES = frozenset({"application/x-msdownload", "application/x-executable"})
# filetype looks at most at the first 8192 bytes of a file.
SIGNATURE_BYTES = 8192


class UploadService:
    """Uploads: the checks before a file is saved, the presigned form, and the confirm
    that checks the content, deduplicates it and makes the file ready."""

    def __init__(
        self,
        session: UnitOfWork,
        files: FileRepositoryProtocol,
        buckets: BucketRepositoryProtocol,
        folders: FolderRepositoryProtocol,
        users: UserRepositoryProtocol,
        bucket_service: BucketService,
        quota: QuotaService,
        storage: ObjectStorageProtocol,
        events: EventPublisherProtocol,
        max_upload_bytes: int,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.session = session
        self.files = files
        self.buckets = buckets
        self.folders = folders
        self.users = users
        self.bucket_service = bucket_service
        self.quota = quota
        self.storage = storage
        self.events = events
        self.max_upload_bytes = max_upload_bytes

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
        # Signing works without MinIO, so check it first: when it is down the browser
        # could not upload anyway, and the pending file would keep its space for a day.
        # It comes before the quota check, which locks the owner until the commit: a slow
        # MinIO must not keep the owner's other uploads waiting.
        self.storage.check_available()

        bucket = self.bucket_service.get_accessible(bucket_id, user.id)
        self._check_new_file(bucket, user, filename, size_bytes, folder_id)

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

    def upload_for_user(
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

    def _check_new_file(
        self,
        bucket: Bucket,
        uploader: User,
        filename: str,
        size_bytes: int,
        folder_id: uuid.UUID | None,
    ) -> None:
        """Checks before a file is saved as pending, for the API and the admin pages."""
        check_name(filename)
        limit = min(uploader.tier.max_file_size_bytes, self.max_upload_bytes)
        if size_bytes > limit:
            raise BusinessRuleError(
                f"The file is larger than the {format_size(limit)} limit."
            )
        check_folder(self.folders, folder_id, bucket.id)
        if self.files.get_ready_by_name(bucket.id, folder_id, filename) is not None:
            raise ConflictError(NAME_TAKEN)
        self.quota.check_upload(bucket, size_bytes)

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
            raise_integrity_error(self.session, error)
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

        # Another file with this name was confirmed since the upload started.
        if (
            self.files.get_ready_by_name(file.bucket_id, file.folder_id, file.filename)
            is not None
        ):
            self._reject_upload(file, upload_key, NAME_TAKEN, ConflictError)

        digest = hashlib.sha256()
        for chunk in self.storage.iter_chunks(upload_key):
            digest.update(chunk)
        content_hash = digest.hexdigest()

        # Deduplication: the uploader already has a file with this content, so the new
        # file reuses its object instead of storing a second copy. The original stays
        # locked until the commit below, so it cannot be deleted with its object meanwhile.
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
            raise_integrity_error(self.session, error)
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
        # Only the request that confirmed the file publishes it, not a retried confirm.
        # The type is the detected one: a declared type could be anything.
        if confirmed and file.uploader_id is not None:
            self.events.publish(
                FileUploaded(
                    file.id,
                    file.uploader_id,
                    detected.mime if detected is not None else None,
                    content_hash,
                )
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

    def _reject_upload(
        self,
        file: File,
        upload_key: str,
        message: str,
        error: type[ServiceError] = BusinessRuleError,
    ) -> NoReturn:
        """The upload cannot be confirmed: remove its object and the pending file, so its
        space is freed at once and the user starts the upload again."""
        self.storage.delete(upload_key)
        self.files.delete(file)
        self.session.commit()
        logger.warning("Upload of file %s rejected: %s", file.id, message)
        raise error(message)
