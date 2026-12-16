from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from pydantic import BaseModel


@runtime_checkable
class CommandSenderProtocol(Protocol):
    def send(self, queue: str, commands: Sequence[BaseModel]) -> None:
        """Puts the commands in the queue, one message each. Returns after the broker
        stored them; raises when it cannot be reached."""
        ...
