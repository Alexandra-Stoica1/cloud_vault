import uuid
from typing import Any, Protocol, runtime_checkable

from app.models import AuditLog


@runtime_checkable
class AuditLogRepositoryProtocol(Protocol):
    def add(
        self,
        action_type: str,
        user_id: uuid.UUID | None = None,
        resource_type: str | None = None,
        resource_id: uuid.UUID | None = None,
        metadata: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> AuditLog: ...
