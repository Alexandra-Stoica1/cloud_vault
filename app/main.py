from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from app.api.container import create_tier_event_subscriber
from app.api.errors import register_exception_handlers
from app.api.middleware import ErrorLoggingMiddleware
from app.api.routers import api_router
from app.core.config import get_settings
from app.core.logging import setup_logging


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
    """Listens to the plan changes made through any instance while the API runs."""
    subscriber = create_tier_event_subscriber()
    subscriber.start()
    yield
    await run_in_threadpool(subscriber.stop)


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings)
    application = FastAPI(
        title=settings.app_name, debug=settings.debug, lifespan=lifespan
    )
    application.include_router(api_router)
    application.add_middleware(ErrorLoggingMiddleware)
    register_exception_handlers(application)

    @application.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/users")

    return application


app = create_app()
