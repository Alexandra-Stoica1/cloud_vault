import logging
import uuid
from collections.abc import Sequence
from typing import NoReturn

from sqlalchemy.exc import IntegrityError

from app.models import Folder
from app.repositories.interfaces import FolderRepositoryProtocol, UnitOfWork
from app.services.bucket_service import BucketService
from app.services.exceptions import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceError,
)

logger = logging.getLogger(__name__)

PARENT_NOT_FOUND = "The parent folder does not exist in this bucket."
NAME_TAKEN = "A folder with this name already exists here."
FOLDER_NOT_FOUND = "Folder not found."
MOVE_INTO_ITSELF = "A folder cannot be moved into itself or into one of its subfolders."
NOT_ALLOWED = "Only the bucket owner or the folder creator can change this folder."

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
        bucket_service: BucketService,
    ) -> None:
        self.session = session
        self.folders = folders
        self.bucket_service = bucket_service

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
        """Rename and/or move the folder (parent_id None = bucket root)."""
        folder = self._get_editable(folder_id, user_id)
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
        """Delete the folder with all its subfolders."""
        folder = self._get_editable(folder_id, user_id)
        # TODO: delete the files of the folder and of its subfolders: their rows, the
        # bucket's used_bytes, and their objects from MinIO once uploads are stored 
        # there. Until then the database keeps the files and moves them to the bucket root.
        self.folders.delete(folder)
        self.session.commit()
        logger.info("Folder %s deleted by user %s", folder_id, user_id)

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
