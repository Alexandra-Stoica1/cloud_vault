import logging
import uuid
from collections.abc import Sequence

from app.models import Folder
from app.repositories.interfaces import FolderRepositoryProtocol, UnitOfWork
from app.services.bucket_service import BucketService

logger = logging.getLogger(__name__)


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
