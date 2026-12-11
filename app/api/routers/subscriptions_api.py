from fastapi import APIRouter

from app.api.container import SubscriptionServiceDep
from app.api.deps import CurrentUser
from app.schemas import CurrentPlanResponse, SubscriptionRequest

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions API"])


@router.get("/me", response_model=CurrentPlanResponse)
def get_my_plan(subscriptions: SubscriptionServiceDep, user: CurrentUser):
    """The plan of the signed-in user, its active subscription (null on the free plan),
    the storage used in the personal buckets and the number of shared buckets."""
    return CurrentPlanResponse.model_validate(subscriptions.get_current(user))


@router.post("", response_model=CurrentPlanResponse)
def change_plan(
    body: SubscriptionRequest, subscriptions: SubscriptionServiceDep, user: CurrentUser
):
    """Move to another plan. A paid plan is bought at once (simulated payment, recorded
    as a confirmed transaction) and lasts 30 days; the free plan ends the subscription.
    400 if the user uses more storage or owns more shared buckets than the plan
    allows; 404 for an unknown plan; 409 for the current plan.
    """
    return CurrentPlanResponse.model_validate(
        subscriptions.change_plan(user, body.tier_id)
    )
