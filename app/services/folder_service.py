import logging
import uuid
from collections.abc import Sequence
from typing import NoReturn

from sqlalchemy.exc import IntegrityError

from app.models import Folder
from app.repositories.interfaces import FolderRepositoryProtocol, UnitOfWork
from app.services.bucket_service import BucketService
from app.services.exceptions import ConflictError, NotFoundError, ServiceError

logger = logging.getLogger(__name__)

PARENT_NOT_FOUND = "The parent folder does not exist in this bucket."
NAME_TAKEN = "A folder with this name already exists here."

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

    def _raise_integrity_error(self, error: IntegrityError) -> NoReturn:
        """Another request saved the same name, or deleted the parent, in the meantime."""
        self.session.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        error_class, message = CONSTRAINT_ERRORS.get(constraint, DEFAULT_ERROR)
        raise error_class(message) from error
