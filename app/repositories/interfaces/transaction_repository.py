import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol, runtime_checkable

from app.models import Transaction


@runtime_checkable
class TransactionRepositoryProtocol(Protocol):
    def get_by_user(self, user_id: uuid.UUID) -> Sequence[Transaction]: ...

    def add(
        self, user_id: uuid.UUID, tier_id: uuid.UUID, amount: Decimal, status: str
    ) -> Transaction: ...
