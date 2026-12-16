from typing import Any

from app.events import TierCreated, TierDeleted, TierEvent, TierUpdated
from app.repositories.interfaces import AuditLogRepositoryProtocol, UnitOfWork

ACTIONS: dict[type, str] = {
    TierCreated: "tier.created",
    TierUpdated: "tier.updated",
    TierDeleted: "tier.deleted",
}


class TierAuditConsumer:
    """Writes who created, changed or deleted a plan, and what changed, to the audit log.
    The entry is saved in its own transaction, after the change itself."""

    execution_priority = 2

    def __init__(
        self, session: UnitOfWork, audit_logs: AuditLogRepositoryProtocol
    ) -> None:
        self.session = session
        self.audit_logs = audit_logs

    def handle(self, event: TierEvent) -> None:
        metadata: dict[str, Any] = {"type": event.tier_type}
        if isinstance(event, TierUpdated):
            metadata["changes"] = event.changes
        try:
            self.audit_logs.add(
                action_type=ACTIONS[type(event)],
                user_id=event.changed_by,
                resource_type="tier",
                resource_id=event.tier_id,
                metadata=metadata,
            )
            self.session.commit()
        except Exception:
            # Leave the session usable for the consumers that run after this one.
            self.session.rollback()
            raise
