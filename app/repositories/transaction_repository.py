import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Transaction


class TransactionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(
        self, user_id: uuid.UUID, tier_id: uuid.UUID, amount: Decimal, status: str
    ) -> Transaction:
        """A payment for a tier, in RON (the column default)."""
        transaction = Transaction(
            user_id=user_id, tier_purchased_id=tier_id, amount=amount, status=status
        )
        self.session.add(transaction)
        self.session.flush()
        return transaction
