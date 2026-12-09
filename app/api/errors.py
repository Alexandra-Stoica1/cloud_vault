import logging
from urllib.parse import quote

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

STATUS_BY_ERROR: dict[type[ServiceError], int] = {
    BusinessRuleError: status.HTTP_400_BAD_REQUEST,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
}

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


async def login_required_handler(
    request: Request, error: LoginRequiredError
) -> RedirectResponse:
    return RedirectResponse(
        f"/login?next={quote(error.next_path)}", status_code=status.HTTP_303_SEE_OTHER
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, service_error_handler)
    app.add_exception_handler(LoginRequiredError, login_required_handler)
