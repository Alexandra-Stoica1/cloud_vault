import uuid

from fastapi import APIRouter, Depends, status

from app.api.container import TierServiceDep
from app.api.deps import get_current_api_admin, get_current_user
from app.schemas import TierRequest, TierResponse

# Any signed-in user can read the plans; only administrators can change them.
router = APIRouter(
    prefix="/api/tiers", tags=["tiers API"], dependencies=[Depends(get_current_user)]
)
admin_only = [Depends(get_current_api_admin)]


@router.get("", response_model=list[TierResponse])
def list_tiers(tiers: TierServiceDep):
    """All plans, cheapest first. Served from the cache after the first request."""
    return tiers.list_all()


@router.get("/{tier_id}", response_model=TierResponse)
def get_tier(tier_id: uuid.UUID, tiers: TierServiceDep):
    return tiers.get(tier_id)


@router.post(
    "",
    response_model=TierResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=admin_only,
)
def create_tier(body: TierRequest, tiers: TierServiceDep):
    """Admins only. 409 if the type is taken."""
    return tiers.create(body)


@router.put("/{tier_id}", response_model=TierResponse, dependencies=admin_only)
def update_tier(tier_id: uuid.UUID, body: TierRequest, tiers: TierServiceDep):
    """Admins only. Replaces the type, the price and the limits."""
    return tiers.update(tier_id, body)


@router.delete(
    "/{tier_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=admin_only
)
def delete_tier(tier_id: uuid.UUID, tiers: TierServiceDep) -> None:
    """Admins only. 409 while the tier is used, 400 for the free tier."""
    tiers.delete(tier_id)
