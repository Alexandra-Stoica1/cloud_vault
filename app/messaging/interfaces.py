from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from app.events import TierEvent


@runtime_checkable
class CommandSenderProtocol(Protocol):
    def send(self, queue: str, commands: Sequence[BaseModel]) -> None:
        """Puts the commands in the queue, one message each. Returns after the broker
        stored them; raises when it cannot be reached."""
        ...


@runtime_checkable
class EventBroadcasterProtocol(Protocol):
    def broadcast(self, exchange: str, event: TierEvent) -> None:
        """Sends the event to every subscriber of the exchange; without subscribers it is
        dropped. Raises when the broker cannot be reached."""
        ...
