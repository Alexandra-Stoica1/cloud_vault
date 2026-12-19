import logging
from typing import Self

from app.core.config import Settings
from app.messaging import STORAGE_DELETES_QUEUE, DeleteStoredObjects
from app.storage import (
    STORAGE_UNREACHABLE_ERRORS,
    ObjectStorageProtocol,
    S3ObjectStorage,
)
from app.workers.queue_worker import QueueWorker

logger = logging.getLogger("app.workers.storage_worker")


class StorageWorker(QueueWorker[DeleteStoredObjects]):
    """Deletes from MinIO the objects of deleted files. A message delivered again does
    no harm: missing objects are ignored."""

    queue = STORAGE_DELETES_QUEUE
    command_type = DeleteStoredObjects
    log_file = "storage-worker.log"
    retry_on = STORAGE_UNREACHABLE_ERRORS

    def __init__(self, storage: ObjectStorageProtocol) -> None:
        self.storage = storage

    @classmethod
    def create(cls, settings: Settings) -> Self:
        return cls(S3ObjectStorage(settings))

    def handle(self, command: DeleteStoredObjects) -> None:
        self.storage.delete_many(command.keys)
        logger.info("%d object(s) deleted", len(command.keys))


if __name__ == "__main__":
    StorageWorker.main()
