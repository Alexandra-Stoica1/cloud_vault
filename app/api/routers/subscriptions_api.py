from fastapi import APIRouter

from app.api.container import SubscriptionServiceDep
from app.api.deps import CurrentUser
from app.schemas import CurrentPlanResponse

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions API"])


@router.get("/me", response_model=CurrentPlanResponse)
def get_my_plan(subscriptions: SubscriptionServiceDep, user: CurrentUser):
    """The plan of the signed-in user, its active subscription (null on the free plan),
    the storage used in the personal buckets and the number of shared buckets."""
    return CurrentPlanResponse.model_validate(subscriptions.get_current(user))
