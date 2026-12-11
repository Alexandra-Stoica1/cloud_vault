from fastapi import APIRouter

from app.api.container import TransactionServiceDep
from app.api.deps import CurrentUser
from app.schemas import TransactionResponse

router = APIRouter(prefix="/api/transactions", tags=["transactions API"])


@router.get("", response_model=list[TransactionResponse])
def get_my_transactions(transactions: TransactionServiceDep, user: CurrentUser):
    """The payments of the signed-in user, newest first."""
    return [
        TransactionResponse.model_validate(transaction)
        for transaction in transactions.list_for_user(user.id)
    ]
