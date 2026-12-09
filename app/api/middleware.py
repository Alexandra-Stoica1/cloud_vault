import logging

from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)


class ErrorLoggingMiddleware:
    """Log, with its traceback, every exception that no exception handler turned into a
    response. The error is raised again, so the server still answers 500.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception:
            # Only the path: the query string could contain data that does not belong in logs.
            logger.exception("Unhandled error on %s %s", scope["method"], scope["path"])
            raise
