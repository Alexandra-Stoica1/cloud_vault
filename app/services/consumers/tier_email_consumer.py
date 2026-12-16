import logging

from app.events import TierUpdated
from app.messaging import (
    PLAN_EMAILS_QUEUE,
    CommandSenderProtocol,
    SendPlanChangedEmail,
)
from app.repositories.interfaces import UserRepositoryProtocol
from app.services.plan_email_service import FIELD_LABELS

logger = logging.getLogger(__name__)


class TierEmailConsumer:
    """Queues one e-mail for each user of a changed plan. The worker
    (app/workers/email_worker.py) sends them, so the admin does not wait for the mail
    server."""

    execution_priority = 3

    def __init__(
        self, users: UserRepositoryProtocol, commands: CommandSenderProtocol
    ) -> None:
        self.users = users
        self.commands = commands

    def handle(self, event: TierUpdated) -> None:
        changes = {
            name: change
            for name, change in event.changes.items()
            if name in FIELD_LABELS
        }
        if not changes:
            return
        commands = [
            SendPlanChangedEmail(
                user_id=user.id,
                email=user.email,
                username=user.username,
                tier_type=event.tier_type,
                changes=changes,
            )
            for user in self.users.get_by_tier(event.tier_id)
        ]
        self.commands.send(PLAN_EMAILS_QUEUE, commands)
        logger.info(
            "%d plan e-mail(s) queued for tier %s", len(commands), event.tier_type
        )
