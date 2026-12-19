import uuid
from collections.abc import Sequence
from contextlib import closing

import pika
from pika.adapters.blocking_connection import BlockingChannel
from pika.exceptions import AMQPError
from pika.exchange_type import ExchangeType
from pydantic import BaseModel

from app.core.config import Settings
from app.events import TierEvent
from app.messaging.events import encode_event

# Without these, a broker that does not answer would hold the request much longer.
SOCKET_TIMEOUT_SECONDS = 3
BLOCKED_TIMEOUT_SECONDS = 10
BROKER_ERRORS = (AMQPError, OSError)


def connect(settings: Settings) -> pika.BlockingConnection:
    parameters = pika.URLParameters(str(settings.rabbitmq_url))
    parameters.socket_timeout = SOCKET_TIMEOUT_SECONDS
    parameters.blocked_connection_timeout = BLOCKED_TIMEOUT_SECONDS
    return pika.BlockingConnection(parameters)


def dead_letter_queue(queue: str) -> str:
    return f"{queue}.dead"


def declare_queue(channel: BlockingChannel, queue: str) -> None:
    """Creates the queue and its dead-letter queue, if they do not exist. The API and the
    worker both call it, so either one can start first. A message the worker rejects is
    moved by the broker to the dead-letter queue, where it waits to be looked at."""
    dead_queue = dead_letter_queue(queue)
    channel.queue_declare(queue=dead_queue, durable=True)
    channel.queue_declare(
        queue=queue,
        durable=True,
        arguments={
            "x-dead-letter-exchange": "",  # the default exchange: straight to a queue
            "x-dead-letter-routing-key": dead_queue,
        },
    )


def declare_fanout_exchange(channel: BlockingChannel, exchange: str) -> None:
    """A fanout exchange copies each message to every queue bound to it."""
    channel.exchange_declare(
        exchange=exchange, exchange_type=ExchangeType.fanout, durable=True
    )


class RabbitMQCommandSender:
    """Opens a connection for each call: pika connections cannot be shared between
    threads, the API runs its requests in several, and commands are sent rarely."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send(self, queue: str, commands: Sequence[BaseModel]) -> None:
        if not commands:
            return
        with closing(connect(self._settings)) as connection:
            channel = connection.channel()
            declare_queue(channel, queue)
            # With confirms, basic_publish waits until the broker stored the message.
            channel.confirm_delivery()
            for command in commands:
                channel.basic_publish(
                    exchange="",  # the default exchange: straight to the queue
                    routing_key=queue,
                    body=command.model_dump_json().encode(),
                    properties=pika.BasicProperties(
                        content_type="application/json",
                        delivery_mode=pika.DeliveryMode.Persistent,
                        message_id=str(uuid.uuid4()),
                        type=type(command).__name__,
                    ),
                    mandatory=True,
                )


class RabbitMQEventBroadcaster:
    """Like RabbitMQCommandSender, opens a connection for each call. There are no confirms:
    an event nobody is subscribed to is simply dropped."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def broadcast(self, exchange: str, event: TierEvent) -> None:
        event_type, body = encode_event(event)
        with closing(connect(self._settings)) as connection:
            channel = connection.channel()
            declare_fanout_exchange(channel, exchange)
            channel.basic_publish(
                exchange=exchange,
                routing_key="",  # ignored by a fanout exchange
                body=body,
                properties=pika.BasicProperties(
                    content_type="application/json",
                    message_id=str(uuid.uuid4()),
                    type=event_type,
                ),
            )
