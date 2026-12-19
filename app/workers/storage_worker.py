import logging
import time
from collections.abc import Sequence
from functools import partial

from pika.adapters.blocking_connection import BlockingChannel
from pika.exceptions import AMQPConnectionError
from pika.spec import Basic, BasicProperties
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.messaging import STORAGE_DELETES_QUEUE, DeleteStoredObjects
from app.messaging.rabbitmq import connect, declare_queue
from app.storage import (
    STORAGE_UNREACHABLE_ERRORS,
    ObjectStorageProtocol,
    S3ObjectStorage,
)

logger = logging.getLogger("app.workers.storage_worker")

LOG_FILE_NAME = "storage-worker.log"
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5


def handle_message(
    storage: ObjectStorageProtocol,
    channel: BlockingChannel,
    method: Basic.Deliver,
    properties: BasicProperties,
    body: bytes,
) -> None:
    """Acknowledges the message only after the objects were deleted. If the worker
    stops before that, the broker gives the message to another worker (at-least-once);
    deleting the same objects again does no harm. A message that cannot be handled is
    rejected, and the broker moves it to the dead-letter queue."""
    message_id = properties.message_id
    try:
        command = DeleteStoredObjects.model_validate_json(body)
    except ValidationError:
        logger.error("Message %s is not valid, dead-lettered", message_id)
        channel.basic_reject(method.delivery_tag, requeue=False)
        return

    try:
        _delete_with_retries(storage, command.keys)
    except Exception:
        logger.exception(
            "%d object(s) of message %s not deleted, dead-lettered",
            len(command.keys),
            message_id,
        )
        channel.basic_reject(method.delivery_tag, requeue=False)
        return
    channel.basic_ack(method.delivery_tag)
    logger.info("%d object(s) of message %s deleted", len(command.keys), message_id)


def _delete_with_retries(storage: ObjectStorageProtocol, keys: Sequence[str]) -> None:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            storage.delete_many(keys)
            return
        except STORAGE_UNREACHABLE_ERRORS as error:
            if attempt == MAX_ATTEMPTS:
                raise
            logger.warning(
                "Attempt %d of %d failed, MinIO is not reachable (%s), "
                "trying again in %d s",
                attempt,
                MAX_ATTEMPTS,
                error,
                RETRY_DELAY_SECONDS,
            )
            time.sleep(RETRY_DELAY_SECONDS)


def consume(settings: Settings, storage: ObjectStorageProtocol) -> None:
    connection = connect(settings)
    try:
        channel = connection.channel()
        declare_queue(channel, STORAGE_DELETES_QUEUE)
        # One message at a time: a busy worker leaves the rest to the others.
        channel.basic_qos(prefetch_count=1)
        channel.basic_consume(
            STORAGE_DELETES_QUEUE, partial(handle_message, storage), auto_ack=False
        )
        logger.info("Worker started, waiting for messages in %s", STORAGE_DELETES_QUEUE)
        channel.start_consuming()
    finally:
        if connection.is_open:
            connection.close()


def main() -> None:
    settings = get_settings()
    setup_logging(settings, LOG_FILE_NAME)
    storage = S3ObjectStorage(settings)
    try:
        while True:
            try:
                consume(settings, storage)
            except AMQPConnectionError as error:
                logger.warning(
                    "No connection to RabbitMQ (%r), trying again in %d s",
                    error,
                    RETRY_DELAY_SECONDS,
                )
                time.sleep(RETRY_DELAY_SECONDS)
    except KeyboardInterrupt:
        logger.info("Worker stopped")


if __name__ == "__main__":
    main()
