from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Consumer[E](Protocol):
    """Handles one kind of event. Each consumer has a single job."""

    execution_priority: int  # lower runs first

    def handle(self, event: E) -> None: ...


@runtime_checkable
class ConsumerServiceProtocol(Protocol):
    def get_consumers(self, event_type: type) -> Sequence[Consumer[Any]]:
        """The consumers of the event type, in the order they run."""
        ...


@runtime_checkable
class EventPublisherProtocol(Protocol):
    def publish(self, event: object) -> None:
        """Called by a service after its change was committed."""
        ...
