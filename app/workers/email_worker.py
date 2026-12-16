import logging
import time
from functools import partial

from pika.adapters.blocking_connection import BlockingChannel
from pika.exceptions import AMQPConnectionError
from pika.spec import Basic, BasicProperties
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.mail import SmtpEmailSender
from app.messaging import PLAN_EMAILS_QUEUE, SendPlanChangedEmail
from app.messaging.rabbitmq import connect, declare_queue
from app.services.plan_email_service import PlanEmailService

logger = logging.getLogger("app.workers.email_worker")

LOG_FILE_NAME = "worker.log"
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 5


def handle_message(
    emails: PlanEmailService,
    channel: BlockingChannel,
    method: Basic.Deliver,
    properties: BasicProperties,
    body: bytes,
) -> None:
    """Acknowledges the message only after the e-mail was sent. If the worker stops
    before that, the broker gives the message to another worker (at-least-once), so in
    rare cases an e-mail is sent twice. A message that cannot be handled is rejected,
    and the broker moves it to the dead-letter queue."""
    message_id = properties.message_id
    try:
        command = SendPlanChangedEmail.model_validate_json(body)
    except ValidationError:
        logger.error("Message %s is not valid, dead-lettered", message_id)
        channel.basic_reject(method.delivery_tag, requeue=False)
        return

    try:
        _send_with_retries(emails, command)
    except Exception:
        logger.exception(
            "E-mail %s for user %s not sent, dead-lettered", message_id, command.user_id
        )
        channel.basic_reject(method.delivery_tag, requeue=False)
        return
    channel.basic_ack(method.delivery_tag)
    logger.info("E-mail %s sent to user %s", message_id, command.user_id)


def _send_with_retries(emails: PlanEmailService, command: SendPlanChangedEmail) -> None:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            emails.send_plan_changed(command)
            return
        except OSError as error:  # refused connection, timeout or any SMTP error
            if attempt == MAX_ATTEMPTS:
                raise
            logger.warning(
                "Attempt %d of %d failed (%r), trying again in %d s",
                attempt,
                MAX_ATTEMPTS,
                error,
                RETRY_DELAY_SECONDS,
            )
            time.sleep(RETRY_DELAY_SECONDS)


def consume(settings: Settings, emails: PlanEmailService) -> None:
    connection = connect(settings)
    try:
        channel = connection.channel()
        declare_queue(channel, PLAN_EMAILS_QUEUE)
        # One message at a time: a busy worker leaves the rest to the others.
        channel.basic_qos(prefetch_count=1)
        channel.basic_consume(
            PLAN_EMAILS_QUEUE, partial(handle_message, emails), auto_ack=False
        )
        logger.info("Worker started, waiting for messages in %s", PLAN_EMAILS_QUEUE)
        channel.start_consuming()
    finally:
        if connection.is_open:
            connection.close()


def main() -> None:
    settings = get_settings()
    setup_logging(settings, LOG_FILE_NAME)
    emails = PlanEmailService(SmtpEmailSender(settings))
    try:
        while True:
            try:
                consume(settings, emails)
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
