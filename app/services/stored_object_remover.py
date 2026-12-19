import logging
from collections.abc import Sequence

from app.messaging import (
    BROKER_ERRORS,
    MAX_KEYS_PER_DELETE,
    STORAGE_DELETES_QUEUE,
    CommandSenderProtocol,
    DeleteStoredObjects,
)
from app.repositories.interfaces import FileRepositoryProtocol
from app.services.file_objects import remove_objects
from app.storage import ObjectStorageProtocol

logger = logging.getLogger(__name__)


class StoredObjectRemover:
    """Removes from MinIO the content of deleted files, after their rows were deleted
    and committed. Objects still used by other files are kept: a duplicate shares the
    object of the file it copies.
    The keys are queued as DeleteStoredObjects commands and the storage worker deletes
    them, so the request does not wait for MinIO. While RabbitMQ is down they are deleted
    here, as before the queue.
    """

    def __init__(
        self,
        files: FileRepositoryProtocol,
        storage: ObjectStorageProtocol,
        commands: CommandSenderProtocol,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.files = files
        self.storage = storage
        self.commands = commands

    def remove_unused(self, keys: Sequence[str]) -> None:
        # A key nobody uses stays unused: new files get new keys, and a duplicate only
        # reuses the key of a file that still exists. So the worker can delete it later.
        in_use = self.files.keys_in_use(keys)
        unused = [key for key in dict.fromkeys(keys) if key not in in_use]
        if not unused:
            return
        commands = [
            DeleteStoredObjects(keys=unused[start : start + MAX_KEYS_PER_DELETE])
            for start in range(0, len(unused), MAX_KEYS_PER_DELETE)
        ]
        try:
            self.commands.send(STORAGE_DELETES_QUEUE, commands)
        except BROKER_ERRORS as error:
            # Deleting an object twice does no harm, so commands that were already
            # queued before the failure can stay.
            logger.warning(
                "RabbitMQ is not reachable (%r), %d object(s) deleted directly",
                error,
                len(unused),
            )
            remove_objects(self.storage, unused)
            return
        logger.info("%d object(s) queued for deletion", len(unused))
