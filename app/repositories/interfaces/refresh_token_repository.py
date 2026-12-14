import uuid
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.models import RefreshToken


@runtime_checkable
class RefreshTokenRepositoryProtocol(Protocol):
    def get_by_hash(self, token_hash: str) -> RefreshToken | None: ...

    def add(
        self, user_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> RefreshToken: ...

    def revoke(self, token: RefreshToken) -> None: ...

    def revoke_all_for_user(self, user_id: uuid.UUID) -> None: ...
