import uuid
from collections.abc import Sequence

from app.models import Transaction
from app.repositories.interfaces import TransactionRepositoryProtocol


class TransactionService:
    def __init__(self, transactions: TransactionRepositoryProtocol) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.transactions = transactions

    def list_for_user(self, user_id: uuid.UUID) -> Sequence[Transaction]:
        """The user's payments, newest first."""
        return self.transactions.get_by_user(user_id)
