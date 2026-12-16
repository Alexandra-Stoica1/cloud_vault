from typing import Protocol, runtime_checkable


@runtime_checkable
class EmailSenderProtocol(Protocol):
    def send(self, to: str, subject: str, body: str) -> None:
        """Sends a plain-text e-mail; raises when the mail server refuses it or cannot be
        reached."""
        ...
