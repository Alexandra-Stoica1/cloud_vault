from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.api.errors import register_exception_handlers
from app.api.middleware import ErrorLoggingMiddleware
from app.api.routers import api_router
from app.core.config import get_settings
from app.core.logging import setup_logging


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings)
    application = FastAPI(title=settings.app_name, debug=settings.debug)
    application.include_router(api_router)
    application.add_middleware(ErrorLoggingMiddleware)
    register_exception_handlers(application)

    @application.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/users")

    return application


app = create_app()
