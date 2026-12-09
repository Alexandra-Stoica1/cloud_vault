import atexit
import json
import logging
import queue
import threading
import time
import urllib.request
from logging.handlers import QueueHandler, QueueListener

logger = logging.getLogger(__name__)

SLACK_TIMEOUT_SECONDS = 5


def escape_slack(text: str) -> str:
    """Slack treats &, < and > as control characters in messages."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class SlackFormatter(logging.Formatter):
    """Short message for the channel: level, logger, message and exception type.
    The traceback, which can contain data, stays in the log file."""

    def __init__(self, app_name: str) -> None:
        super().__init__()
        self.app_name = app_name

    def format(self, record: logging.LogRecord) -> str:
        lines = [
            f":rotating_light: *{record.levelname}* in {escape_slack(self.app_name)}",
            f"`{record.name}`: {escape_slack(record.getMessage())}",
        ]
        if record.exc_info and record.exc_info[0] is not None:
            lines.append(f"Exception: `{record.exc_info[0].__name__}`")
        lines.append(f"Time: {self.formatTime(record)}. Details in the log file.")
        return "\n".join(lines)


class ThrottleFilter(logging.Filter):
    """Let the same error through at most once every `interval_seconds`, so an error
    repeated on every request does not flood the channel. The file still gets them all."""

    def __init__(self, interval_seconds: float) -> None:
        super().__init__()
        self.interval_seconds = interval_seconds
        self._last_sent: dict[tuple[str, str, str], float] = {}
        self._lock = threading.Lock()

    def filter(self, record: logging.LogRecord) -> bool:
        exc_type = record.exc_info[0] if record.exc_info else None
        # The message template, not the final text: the same error on other ids is a repeat.
        key = (record.name, str(record.msg), exc_type.__name__ if exc_type else "")
        now = time.monotonic()
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and now - last < self.interval_seconds:
                return False
            self._last_sent[key] = now
        return True


class SlackWebhookHandler(logging.Handler):
    """POST each record to a Slack incoming webhook. It runs on the QueueListener thread,
    so a slow or unreachable Slack never delays a request."""

    def __init__(
        self, webhook_url: str, timeout: float = SLACK_TIMEOUT_SECONDS
    ) -> None:
        super().__init__()
        self.webhook_url = webhook_url
        self.timeout = timeout

    def emit(self, record: logging.LogRecord) -> None:
        # The QueueHandler already replaced the message with the SlackFormatter text.
        body = json.dumps({"text": record.getMessage()}).encode("utf-8")
        request = urllib.request.Request(
            self.webhook_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout):
                pass
        except Exception as error:  # Slack being down must not break the application  # noqa: BLE001
            # WARNING is below the Slack level, so this only reaches the file and console.
            logger.warning("Could not send an error to Slack: %s", type(error).__name__)


def add_slack_handler(
    root: logging.Logger, webhook_url: str, app_name: str, interval_seconds: int
) -> None:
    """Send the ERROR and CRITICAL records to Slack. The request thread only puts the
    record in a queue; a background thread (QueueListener) makes the HTTP call."""
    records: queue.Queue[logging.LogRecord] = queue.Queue()

    queue_handler = QueueHandler(records)
    queue_handler.setLevel(logging.ERROR)
    queue_handler.setFormatter(SlackFormatter(app_name))
    queue_handler.addFilter(ThrottleFilter(interval_seconds))

    listener = QueueListener(records, SlackWebhookHandler(webhook_url))
    listener.start()
    atexit.register(listener.stop)  # send what is still queued when the process exits

    root.addHandler(queue_handler)
