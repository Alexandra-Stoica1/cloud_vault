import logging
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.events.interfaces import Consumer, ConsumerServiceProtocol

logger = logging.getLogger(__name__)


class ConsumerService:
    def __init__(self, consumers: Mapping[type, Iterable[Consumer[Any]]]) -> None:
        self._consumers = {
            event_type: sorted(handlers, key=lambda c: c.execution_priority)
            for event_type, handlers in consumers.items()
        }

    def get_consumers(self, event_type: type) -> Sequence[Consumer[Any]]:
        return self._consumers.get(event_type, [])


class EventPublisher:
    def __init__(self, consumers: ConsumerServiceProtocol) -> None:
        self.consumers = consumers

    def publish(self, event: object) -> None:
        """Runs the consumers one after the other, in the request that made the change."""
        event_name = type(event).__name__
        for consumer in self.consumers.get_consumers(type(event)):
            consumer_name = type(consumer).__name__
            try:
                consumer.handle(event)
            except Exception:
                # One consumer must not stop the others, nor fail a change already saved.
                logger.exception("%s failed to handle %s", consumer_name, event_name)
            else:
                logger.info("%s handled by %s", event_name, consumer_name)
