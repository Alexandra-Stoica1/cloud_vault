import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Transaction


class TransactionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_user(self, user_id: uuid.UUID) -> Sequence[Transaction]:
        """The user's payments with the tier bought, newest first."""
        stmt = (
            select(Transaction)
            .where(Transaction.user_id == user_id)
            .options(joinedload(Transaction.tier_purchased))
            .order_by(Transaction.created_at.desc())
        )
        return self.session.scalars(stmt).all()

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
