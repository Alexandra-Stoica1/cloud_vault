from decimal import Decimal

from app.core.formatting import format_size
from app.mail import EmailSenderProtocol
from app.messaging import SendPlanChangedEmail

# The changes a user is told about, in the order of the e-mail. A new description or
# code does not change what the user gets, so it is not worth an e-mail.
FIELD_LABELS = {
    "price_ron": "Price",
    "storage_limit_bytes": "Storage",
    "max_file_size_bytes": "Maximum file size",
    "max_shared_buckets": "Shared buckets",
}


class PlanEmailService:
    """Writes and sends the e-mails about plans. Used by the worker."""

    def __init__(self, email_sender: EmailSenderProtocol) -> None:
        self.email_sender = email_sender

    def send_plan_changed(self, command: SendPlanChangedEmail) -> None:
        lines = [
            f"- {label}: {_format(name, change['old'])} -> {_format(name, change['new'])}"
            for name, label in FIELD_LABELS.items()
            if (change := command.changes.get(name)) is not None
        ]
        body = "\n".join(
            [
                f"Hello {command.username},",
                "",
                f"Your CloudVault plan '{command.tier_type}' has changed:",
                "",
                *lines,
                "",
                "The new limits apply right away.",
                "A new price applies the next time you buy the plan.",
            ]
        )
        self.email_sender.send(
            to=command.email,
            subject=f"Your CloudVault plan '{command.tier_type}' has changed",
            body=body,
        )


def _format(name: str, value: str | int | None) -> str:
    if value is None:  # only max_shared_buckets can be NULL
        return "unlimited"
    if name == "price_ron":
        return f"{Decimal(value):.2f} RON"
    if name.endswith("_bytes"):
        return format_size(int(value))
    return str(value)
