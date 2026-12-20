import uuid
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from app.models import Tier, User, UserSettings


@runtime_checkable
class UserRepositoryProtocol(Protocol):
    def get_all(self) -> Sequence[User]: ...

    def get_by_id(self, user_id: uuid.UUID) -> User | None: ...

    def lock(self, user_id: uuid.UUID) -> None: ...

    def lock_active_admins(self) -> list[uuid.UUID]: ...

    def get_by_email(self, email: str) -> User | None: ...

    def get_by_username(self, username: str) -> User | None: ...

    def get_by_tier(self, tier_id: uuid.UUID) -> Sequence[User]: ...

    def add(
        self,
        email: str,
        username: str,
        password_hash: str,
        tier_id: uuid.UUID,
        referral_code: str,
        bio: str | None = None,
        email_verified: bool = False,
    ) -> User: ...

    def update(
        self,
        user: User,
        email: str,
        username: str,
        tier_id: uuid.UUID,
        bio: str | None,
        email_verified: bool,
    ) -> User: ...

    def set_tier(self, user: User, tier: Tier) -> None: ...

    def set_password_hash(self, user: User, password_hash: str) -> None: ...

    def update_settings(self, user: User, dedup_enabled: bool) -> UserSettings: ...

    def soft_delete(self, user: User) -> None: ...
