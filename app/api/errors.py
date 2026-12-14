import logging
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.deps import LoginRequiredError
from app.services.exceptions import (
    AuthenticationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceError,
)
from app.storage import STORAGE_UNREACHABLE_ERRORS

STATUS_BY_ERROR: dict[type[ServiceError], int] = {
    BusinessRuleError: status.HTTP_400_BAD_REQUEST,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
}
STORAGE_UNAVAILABLE = "The file storage is not available right now. Try again later."

logger = logging.getLogger(__name__)


async def service_error_handler(request: Request, error: ServiceError) -> JSONResponse:
    status_code = next(
        (code for cls, code in STATUS_BY_ERROR.items() if isinstance(error, cls)),
        status.HTTP_400_BAD_REQUEST,
    )
    logger.info(
        "%s %s refused with %s: %s",
        request.method,
        request.url.path,
        status_code,
        error.message,
    )
    headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
    return JSONResponse(
        {"detail": error.message}, status_code=status_code, headers=headers
    )


async def storage_error_handler(request: Request, error: Exception) -> JSONResponse:
    """MinIO is down or refused a request the API made: the details stay in the log."""
    if isinstance(error, STORAGE_UNREACHABLE_ERRORS):
        # MinIO is down: the cause is known, so one line instead of a traceback.
        logger.error(
            "%s %s failed: the object storage is not reachable (%s)",
            request.method,
            request.url.path,
            error,
        )
    else:
        logger.error(
            "%s %s failed in the object storage",
            request.method,
            request.url.path,
            exc_info=error,
        )
    return JSONResponse(
        {"detail": STORAGE_UNAVAILABLE},
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


async def login_required_handler(
    request: Request, error: LoginRequiredError
) -> RedirectResponse:
    return RedirectResponse(
        f"/login?next={quote(error.next_path)}", status_code=status.HTTP_303_SEE_OTHER
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, service_error_handler)
    # boto3 errors: BotoCoreError (connection, timeout) and ClientError (refused request).
    app.add_exception_handler(BotoCoreError, storage_error_handler)
    app.add_exception_handler(ClientError, storage_error_handler)
    app.add_exception_handler(LoginRequiredError, login_required_handler)
