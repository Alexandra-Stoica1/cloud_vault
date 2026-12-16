import smtplib
from email.message import EmailMessage

from app.core.config import Settings

SMTP_TIMEOUT_SECONDS = 10


class SmtpEmailSender:
    """Plain SMTP, without encryption or login: made for Mailpit on this machine."""

    def __init__(self, settings: Settings) -> None:
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._from = settings.mail_from

    def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self._from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP(
            self._host, self._port, timeout=SMTP_TIMEOUT_SECONDS
        ) as server:
            server.send_message(message)
