import logging
from typing import Self

from app.core.config import Settings
from app.mail import SmtpEmailSender
from app.messaging import PLAN_EMAILS_QUEUE, SendPlanChangedEmail
from app.services.plan_email_service import PlanEmailService
from app.workers.queue_worker import QueueWorker

logger = logging.getLogger("app.workers.email_worker")


class EmailWorker(QueueWorker[SendPlanChangedEmail]):
    """Sends the e-mails about changed plans. A message delivered again sends the
    e-mail twice, which is better than a missing e-mail."""

    queue = PLAN_EMAILS_QUEUE
    command_type = SendPlanChangedEmail
    log_file = "worker.log"
    # OSError: refused connection, timeout or any SMTP error.
    retry_on = (OSError,)

    def __init__(self, emails: PlanEmailService) -> None:
        self.emails = emails

    @classmethod
    def create(cls, settings: Settings) -> Self:
        return cls(PlanEmailService(SmtpEmailSender(settings)))

    def handle(self, command: SendPlanChangedEmail) -> None:
        self.emails.send_plan_changed(command)
        logger.info("E-mail sent to user %s", command.user_id)


if __name__ == "__main__":
    EmailWorker.main()
