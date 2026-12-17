from fastapi import APIRouter, status

from app.api.container import PointsServiceDep
from app.api.deps import CurrentUser
from app.schemas import (
    PointsHistoryResponse,
    PointsSummaryResponse,
    RedemptionRequest,
    RedemptionResponse,
    RewardResponse,
)

router = APIRouter(prefix="/api/points", tags=["points API"])


@router.get("/me", response_model=PointsSummaryResponse)
def get_my_points(points: PointsServiceDep, user: CurrentUser):
    """The points balance and the login streak of the signed-in user."""
    return PointsSummaryResponse.model_validate(points.get_summary(user.id))


@router.get("/me/history", response_model=list[PointsHistoryResponse])
def get_my_history(points: PointsServiceDep, user: CurrentUser):
    """The points the signed-in user earned and spent, newest first. Spent points are
    negative."""
    return [
        PointsHistoryResponse.model_validate(entry)
        for entry in points.get_history(user.id)
    ]


@router.get("/rewards", response_model=list[RewardResponse])
def get_rewards(points: PointsServiceDep, user: CurrentUser):
    """The rewards that can be bought with points, cheapest first. `available` is false
    for those that cannot be redeemed yet."""
    return [RewardResponse.model_validate(reward) for reward in points.list_rewards()]


@router.post(
    "/me/redemptions",
    response_model=RedemptionResponse,
    status_code=status.HTTP_201_CREATED,
)
def redeem_reward(body: RedemptionRequest, points: PointsServiceDep, user: CurrentUser):
    """Spend points on a reward. Storage rewards add to the storage limit until they
    expire; an extra shared bucket is permanent. 400 if the balance is too low, the
    reward cannot be redeemed yet, or the plan already allows any number of shared
    buckets; 404 for an unknown reward.
    """
    return RedemptionResponse.model_validate(points.redeem(user, body.reward_id))
