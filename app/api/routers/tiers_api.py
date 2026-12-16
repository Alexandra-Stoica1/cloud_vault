import uuid

from fastapi import APIRouter, Depends, status

from app.api.container import TierServiceDep
from app.api.deps import CurrentApiAdmin, get_current_user
from app.schemas import TierRequest, TierResponse

# Any signed-in user can read the plans; only administrators can change them.
router = APIRouter(
    prefix="/api/tiers", tags=["tiers API"], dependencies=[Depends(get_current_user)]
)


@router.get("", response_model=list[TierResponse])
def list_tiers(tiers: TierServiceDep):
    """All plans, cheapest first. Served from the cache after the first request."""
    return tiers.list_all()


@router.get("/{tier_id}", response_model=TierResponse)
def get_tier(tier_id: uuid.UUID, tiers: TierServiceDep):
    return tiers.get(tier_id)


@router.post("", response_model=TierResponse, status_code=status.HTTP_201_CREATED)
def create_tier(body: TierRequest, tiers: TierServiceDep, admin: CurrentApiAdmin):
    """Admins only. 409 if the type is taken."""
    return tiers.create(body, changed_by=admin.id)


@router.put("/{tier_id}", response_model=TierResponse)
def update_tier(
    tier_id: uuid.UUID, body: TierRequest, tiers: TierServiceDep, admin: CurrentApiAdmin
):
    """Admins only. Replaces the type, the price and the limits."""
    return tiers.update(tier_id, body, changed_by=admin.id)


@router.delete("/{tier_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tier(
    tier_id: uuid.UUID, tiers: TierServiceDep, admin: CurrentApiAdmin
) -> None:
    """Admins only. 409 while the tier is used, 400 for the free tier."""
    tiers.delete(tier_id, changed_by=admin.id)
