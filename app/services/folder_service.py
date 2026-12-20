import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import NoReturn

from sqlalchemy.exc import IntegrityError, InvalidRequestError

from app.models import FileStatus, Folder
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
    FolderRepositoryProtocol,
    UnitOfWork,
)
from app.services.bucket_service import BucketService
from app.services.exceptions import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceError,
)
from app.services.file_objects import stored_key
from app.services.stored_object_remover import StoredObjectRemover

logger = logging.getLogger(__name__)

PARENT_NOT_FOUND = "The parent folder does not exist in this bucket."
NAME_TAKEN = "A folder with this name already exists here."
FOLDER_NOT_FOUND = "Folder not found."
MOVE_INTO_ITSELF = "A folder cannot be moved into itself or into one of its subfolders."
NOT_ALLOWED = "Only the bucket owner or the folder creator can change this folder."
OTHERS_FILES = (
    "The folder contains files of other users: only the bucket owner can delete it."
)

# Database constraint name -> error raised when a concurrent request wins the race.
CONSTRAINT_ERRORS: dict[str, tuple[type[ServiceError], str]] = {
    "uq_folders_bucket_id_parent_id_name": (ConflictError, NAME_TAKEN),
    "fk_folders_parent_id_folders": (NotFoundError, PARENT_NOT_FOUND),
}
DEFAULT_ERROR = (ConflictError, "The folder could not be saved.")


class FolderService:
    def __init__(
        self,
        session: UnitOfWork,
        folders: FolderRepositoryProtocol,
        files: FileRepositoryProtocol,
        buckets: BucketRepositoryProtocol,
        bucket_service: BucketService,
        objects: StoredObjectRemover,
    ) -> None:
        self.session = session
        self.folders = folders
        self.files = files
        self.buckets = buckets
        self.bucket_service = bucket_service
        self.objects = objects

    def list_by_bucket(
        self, bucket_id: uuid.UUID, user_id: uuid.UUID
    ) -> Sequence[Folder]:
        """All folders of the bucket as a flat list, sorted by name; the client builds
        the tree from parent_id. 404 if the user has no access to the bucket."""
        self.bucket_service.get_accessible(bucket_id, user_id)
        return self.folders.get_by_bucket(bucket_id)

    def create(
        self,
        bucket_id: uuid.UUID,
        user_id: uuid.UUID,
        name: str,
        parent_id: uuid.UUID | None,
    ) -> Folder:
        """Create a folder at the bucket root or inside parent_id."""
        self.bucket_service.get_accessible(bucket_id, user_id)
        self._check_parent(bucket_id, parent_id)
        self._check_name_free(bucket_id, parent_id, name)
        try:
            folder = self.folders.add(
                bucket_id=bucket_id, parent_id=parent_id, name=name, created_by=user_id
            )
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(folder)
        logger.info(
            "Folder %s created in bucket %s by user %s", folder.id, bucket_id, user_id
        )
        return folder

    def update(
        self,
        folder_id: uuid.UUID,
        user_id: uuid.UUID,
        name: str,
        parent_id: uuid.UUID | None,
    ) -> Folder:
        """Rename and/or move the folder (parent_id None = bucket root).

        The bucket is locked first (see _lock_bucket): two moves at the same time (A into
        B, B into A) could otherwise both pass the check and make a cycle, and a move
        back to the old parent, compared with the parent read before, would be lost."""
        folder = self._get_editable(folder_id, user_id)
        self._lock_bucket(folder)
        if parent_id != folder.parent_id:
            new_parent = self._check_parent(folder.bucket_id, parent_id)
            self._check_not_inside(folder, new_parent)
        self._check_name_free(folder.bucket_id, parent_id, name, exclude_id=folder.id)
        try:
            self.folders.update(folder, name=name, parent_id=parent_id)
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(folder)
        logger.info("Folder %s updated by user %s", folder.id, user_id)
        return folder

    def delete(self, folder_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """Delete the folder with its subfolders and every file in them, content
        included. If the folder holds files of other users, only the bucket owner may
        delete it.

        The bucket is locked first (see _lock_bucket), so a folder moved into the
        subtree meanwhile is either moved before the subtree is read, and its files are
        checked, or waits for the delete and then finds its new parent gone."""
        folder = self._get_editable(folder_id, user_id)
        self._lock_bucket(folder)
        bucket_id = folder.bucket_id
        files = self.files.get_in_folders(self._subtree_ids(folder))
        if user_id != folder.bucket.owner_id and any(
            file.uploader_id != user_id for file in files
        ):
            raise PermissionDeniedError(OTHERS_FILES)

        # Read before the delete: the deleted files cannot be used after the commit.
        keys = [stored_key(file) for file in files]
        # Only confirmed files were added to used_bytes.
        freed = sum(f.size_bytes for f in files if f.status == FileStatus.READY)
        self.files.delete_many([file.id for file in files])
        if freed:
            self.buckets.add_used_bytes(bucket_id, -freed)
        self.folders.delete(folder)  # the subfolders go with it (ON DELETE CASCADE)
        self.session.commit()
        self.objects.remove_unused(keys)
        logger.info(
            "Folder %s deleted with %d file(s) by user %s",
            folder_id,
            len(files),
            user_id,
        )

    def _lock_bucket(self, folder: Folder) -> None:
        """Locks the folder's bucket until the commit, so the changes to the folders of
        one bucket (rename, move, delete) run one after the other, then reads the folder
        again as the previous change saved it. 404 if that change deleted it."""
        self.buckets.lock(folder.bucket_id)
        try:
            self.session.refresh(folder)
        except InvalidRequestError:
            # refresh raises when the row is gone: deleted after _get_editable read it.
            raise NotFoundError(FOLDER_NOT_FOUND) from None

    def _subtree_ids(self, folder: Folder) -> list[uuid.UUID]:
        """The folder and all its subfolders, found among the folders of its bucket."""
        children: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        for other in self.folders.get_by_bucket(folder.bucket_id):
            if other.parent_id is not None:
                children[other.parent_id].append(other.id)
        ids: list[uuid.UUID] = []
        pending = [folder.id]
        while pending:
            current = pending.pop()
            ids.append(current)
            pending.extend(children[current])
        return ids

    def _check_parent(
        self, bucket_id: uuid.UUID, parent_id: uuid.UUID | None
    ) -> Folder | None:
        """The parent must exist in the same bucket. None = bucket root."""
        if parent_id is None:
            return None
        parent = self.folders.get_by_id(parent_id)
        if parent is None or parent.bucket_id != bucket_id:
            raise NotFoundError(PARENT_NOT_FOUND)
        return parent

    def _check_name_free(
        self,
        bucket_id: uuid.UUID,
        parent_id: uuid.UUID | None,
        name: str,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        existing = self.folders.get_by_name(bucket_id, parent_id, name)
        if existing is not None and existing.id != exclude_id:
            raise ConflictError(NAME_TAKEN)

    def _get_editable(self, folder_id: uuid.UUID, user_id: uuid.UUID) -> Folder:
        """The folder, if the user may change it: the bucket owner or its creator.
        404 if it does not exist or the user has no access to its bucket."""
        folder = self.folders.get_by_id(folder_id)
        if folder is None:
            raise NotFoundError(FOLDER_NOT_FOUND)
        try:
            bucket = self.bucket_service.get_accessible(folder.bucket_id, user_id)
        except NotFoundError:
            raise NotFoundError(FOLDER_NOT_FOUND) from None
        if user_id not in (bucket.owner_id, folder.created_by):
            raise PermissionDeniedError(NOT_ALLOWED)
        return folder

    def _check_not_inside(self, folder: Folder, new_parent: Folder | None) -> None:
        """Walk up from the new parent to the root: meeting the folder itself means
        the move would put it inside its own subtree (a cycle)."""
        current = new_parent
        while current is not None:
            if current.id == folder.id:
                raise BusinessRuleError(MOVE_INTO_ITSELF)
            current = (
                self.folders.get_by_id(current.parent_id)
                if current.parent_id is not None
                else None
            )

    def _raise_integrity_error(self, error: IntegrityError) -> NoReturn:
        """Another request saved the same name, or deleted the parent, in the meantime."""
        self.session.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        error_class, message = CONSTRAINT_ERRORS.get(constraint, DEFAULT_ERROR)
        raise error_class(message) from error
