from fastapi import APIRouter

from app.api.routers import (
    admin_auth,
    auth,
    buckets,
    buckets_api,
    files,
    files_api,
    folders_api,
    health,
    points_api,
    settings_api,
    subscriptions_api,
    tiers_api,
    transactions_api,
    users,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(buckets_api.router)
api_router.include_router(admin_auth.router)
api_router.include_router(users.router)
api_router.include_router(buckets.router)
api_router.include_router(files.router)
api_router.include_router(tiers_api.router)
api_router.include_router(folders_api.router)
api_router.include_router(files_api.router)
api_router.include_router(subscriptions_api.router)
api_router.include_router(transactions_api.router)
api_router.include_router(settings_api.router)
api_router.include_router(points_api.router)

__all__ = ["api_router"]
