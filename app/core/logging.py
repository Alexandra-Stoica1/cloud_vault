import logging
import sys
from logging.handlers import TimedRotatingFileHandler

from app.core.config import Settings
from app.core.slack_logging import add_slack_handler

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
LOG_FILE_NAME = "app.log"
FILE_HANDLER_NAME = "cloudvault_file"
# uvicorn's own loggers do not pass their records to the root logger.
UVICORN_LOGGERS = ("uvicorn", "uvicorn.access")


def setup_logging(settings: Settings, file_name: str = LOG_FILE_NAME) -> None:
    """Send every log record to the console and to a file in logs/: app.log for the API,
    worker.log for the worker. The file is rotated at midnight (app.log.2026-12-09, ...)
    and only the last `log_retention_days` are kept."""
    root = logging.getLogger()
    if any(handler.get_name() == FILE_HANDLER_NAME for handler in root.handlers):
        return  # already configured

    formatter = logging.Formatter(LOG_FORMAT)

    settings.log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = TimedRotatingFileHandler(
        settings.log_dir / file_name,
        when="midnight",
        backupCount=settings.log_retention_days,
        encoding="utf-8",
        delay=True,
    )
    file_handler.set_name(FILE_HANDLER_NAME)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setFormatter(formatter)

    root.setLevel(settings.log_level)
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    # pika logs every step of a connection, and each failure several times; the code that
    # uses it logs the error once.
    logging.getLogger("pika").setLevel(logging.CRITICAL)

    # The server logs (startup, requests) go to the same file.
    for name in UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        if not uvicorn_logger.propagate:
            uvicorn_logger.addHandler(file_handler)

    webhook_url = (
        settings.slack_webhook_url.get_secret_value()
        if settings.slack_webhook_url
        else ""
    )
    if webhook_url:
        add_slack_handler(
            root,
            webhook_url,
            settings.app_name,
            settings.slack_alert_interval_seconds,
        )
