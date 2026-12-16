import logging
import threading
from collections.abc import Callable

from pika.adapters.blocking_connection import BlockingChannel
from pika.exceptions import AMQPError
from pika.spec import Basic, BasicProperties

from app.core.config import Settings
from app.events import TierEvent
from app.messaging.events import decode_event
from app.messaging.rabbitmq import connect, declare_fanout_exchange

logger = logging.getLogger(__name__)

RETRY_DELAY_SECONDS = 5
# How often the thread checks whether the application is stopping.
POLL_SECONDS = 1


class RabbitMQEventSubscriber:
    """Receives the events of a fanout exchange in a background thread, for as long as
    the application runs. Every instance has its own temporary queue, so each of them
    gets every event."""

    def __init__(
        self,
        settings: Settings,
        exchange: str,
        on_event: Callable[[TierEvent], None],
        on_subscribed: Callable[[], None],
    ) -> None:
        """`on_subscribed` runs after each (re)connection: the events published while
        this instance was not connected are lost."""
        self._settings = settings
        self._exchange = exchange
        self._on_event = on_event
        self._on_subscribed = on_subscribed
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="event-subscriber", daemon=True
        )

    def start(self) -> None:
        """Returns at once; the API also starts while RabbitMQ is down."""
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        self._thread.join(timeout=RETRY_DELAY_SECONDS)

    def _run(self) -> None:
        connected = True  # so that only the first failure of an outage is logged
        while not self._stopping.is_set():
            try:
                connection = connect(self._settings)
                try:
                    self._subscribe(connection.channel())
                    connected = True
                    while not self._stopping.is_set():
                        connection.process_data_events(time_limit=POLL_SECONDS)
                finally:
                    if connection.is_open:
                        connection.close()
            except (AMQPError, OSError) as error:
                if connected:
                    logger.warning(
                        "Not subscribed to %s (%r), trying again every %d s",
                        self._exchange,
                        error,
                        RETRY_DELAY_SECONDS,
                    )
                connected = False
                self._stopping.wait(RETRY_DELAY_SECONDS)

    def _subscribe(self, channel: BlockingChannel) -> None:
        declare_fanout_exchange(channel, self._exchange)
        # The broker chooses the name; the queue is deleted when the connection closes.
        queue = channel.queue_declare(queue="", exclusive=True).method.queue
        channel.queue_bind(queue=queue, exchange=self._exchange)
        # No acknowledgements: a lost event only means a plan stays cached until it
        # expires, which is not worth sending it again (at-most-once).
        channel.basic_consume(queue, self._handle, auto_ack=True)
        logger.info("Subscribed to %s with the queue %s", self._exchange, queue)
        self._on_subscribed()

    def _handle(
        self,
        channel: BlockingChannel,
        method: Basic.Deliver,
        properties: BasicProperties,
        body: bytes,
    ) -> None:
        try:
            self._on_event(decode_event(properties.type, body))
        except Exception:
            # One bad message must not end the subscription.
            logger.exception("%s from %s not handled", properties.type, self._exchange)
        else:
            logger.info("%s received from %s", properties.type, self._exchange)
