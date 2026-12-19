import logging
import time
from abc import ABC, abstractmethod
from typing import ClassVar, Generic, Self, TypeVar

from pika.adapters.blocking_connection import BlockingChannel
from pika.exceptions import AMQPConnectionError
from pika.spec import Basic, BasicProperties
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.messaging.rabbitmq import connect, declare_queue

logger = logging.getLogger(__name__)

CommandT = TypeVar("CommandT", bound=BaseModel)


class QueueWorker(ABC, Generic[CommandT]):
    """A program that handles the commands of one RabbitMQ queue, one at a time.

    The subclass says which queue, which command and which errors are worth another
    attempt, and what to do with one command (handle). Reading the messages, the
    retries, the acknowledgements and the dead-letter queue are the same for every
    worker and stay here.
    """

    queue: ClassVar[str]
    command_type: type[CommandT]
    log_file: ClassVar[str]
    # Errors worth another attempt; any other error dead-letters the message at once.
    retry_on: ClassVar[tuple[type[Exception], ...]] = ()

    MAX_ATTEMPTS: ClassVar[int] = 3
    RETRY_DELAY_SECONDS: ClassVar[int] = 5

    @classmethod
    @abstractmethod
    def create(cls, settings: Settings) -> Self:
        """Builds the worker with its real dependencies (SMTP, MinIO, ...)."""

    @abstractmethod
    def handle(self, command: CommandT) -> None:
        """Does the work of one command; raises when it cannot be done. A message may be
        delivered twice (at-least-once), so handling it again must be acceptable."""

    @classmethod
    def main(cls) -> None:
        """Entry point of `python -m app.workers.<name>`."""
        settings = get_settings()
        setup_logging(settings, cls.log_file)
        cls.create(settings).run(settings)

    def run(self, settings: Settings) -> None:
        """Handles messages until Ctrl+C; reconnects while RabbitMQ is down."""
        try:
            while True:
                try:
                    self._consume(settings)
                except AMQPConnectionError as error:
                    logger.warning(
                        "No connection to RabbitMQ (%r), trying again in %d s",
                        error,
                        self.RETRY_DELAY_SECONDS,
                    )
                    time.sleep(self.RETRY_DELAY_SECONDS)
        except KeyboardInterrupt:
            logger.info("Worker stopped")

    def on_message(
        self,
        channel: BlockingChannel,
        method: Basic.Deliver,
        properties: BasicProperties,
        body: bytes,
    ) -> None:
        """Acknowledges the message only after handle() finished. If the worker stops
        before that, the broker gives the message to another worker. A message that
        cannot be handled is rejected, and the broker moves it to the dead-letter
        queue."""
        message_id = properties.message_id
        try:
            command = self.command_type.model_validate_json(body)
        except ValidationError:
            logger.error("Message %s is not valid, dead-lettered", message_id)
            channel.basic_reject(method.delivery_tag, requeue=False)
            return

        try:
            self._handle_with_retries(command)
        except Exception:
            logger.exception("Message %s not handled, dead-lettered", message_id)
            channel.basic_reject(method.delivery_tag, requeue=False)
            return
        channel.basic_ack(method.delivery_tag)
        logger.info("Message %s handled", message_id)

    def _handle_with_retries(self, command: CommandT) -> None:
        for attempt in range(1, self.MAX_ATTEMPTS):
            try:
                self.handle(command)
                return
            except self.retry_on as error:
                logger.warning(
                    "Attempt %d of %d failed (%r), trying again in %d s",
                    attempt,
                    self.MAX_ATTEMPTS,
                    error,
                    self.RETRY_DELAY_SECONDS,
                )
                time.sleep(self.RETRY_DELAY_SECONDS)
        self.handle(command)  # the last attempt: its error is raised

    def _consume(self, settings: Settings) -> None:
        connection = connect(settings)
        try:
            channel = connection.channel()
            declare_queue(channel, self.queue)
            # One message at a time: a busy worker leaves the rest to the others.
            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(self.queue, self.on_message, auto_ack=False)
            logger.info("Worker started, waiting for messages in %s", self.queue)
            channel.start_consuming()
        finally:
            if connection.is_open:
                connection.close()
