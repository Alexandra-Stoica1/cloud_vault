from typing import Protocol, runtime_checkable


@runtime_checkable
class UnitOfWork(Protocol):
    """Saves or discards the changes of one request (implemented by SQLAlchemy's Session)."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def refresh(self, instance: object) -> None: ...
