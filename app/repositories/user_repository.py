import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LoginStreak, PointsAccount, Tier, User, UserSettings


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    @staticmethod
    def _active():
        """Every read goes through here, so soft-deleted users are never returned."""
        return select(User).where(User.deleted_at.is_(None))

    def get_all(self) -> Sequence[User]:
        return self.session.scalars(self._active().order_by(User.username)).all()

    def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self.session.scalar(self._active().where(User.id == user_id))

    def lock(self, user_id: uuid.UUID) -> None:
        """Locks the user's row until the transaction ends (SELECT ... FOR NO KEY
        UPDATE). NO KEY: rows that only point to the user, such as new files, can still
        be inserted meanwhile."""
        self.session.execute(
            select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        )

    def lock_active_admins(self) -> list[uuid.UUID]:
        """Locks the rows of the active administrators until the transaction ends and
        returns their ids. Always in the same order, so two transactions cannot wait
        for each other. A row deleted meanwhile is left out once its lock is free."""
        stmt = (
            select(User.id)
            .where(User.is_admin.is_(True), User.deleted_at.is_(None))
            .order_by(User.id)
            .with_for_update(key_share=True)
        )
        return list(self.session.scalars(stmt))

    def get_by_email(self, email: str) -> User | None:
        return self.session.scalar(self._active().where(User.email == email))

    def get_by_username(self, username: str) -> User | None:
        return self.session.scalar(self._active().where(User.username == username))

    def get_by_tier(self, tier_id: uuid.UUID) -> Sequence[User]:
        """The users who are on the plan now."""
        return self.session.scalars(
            self._active().where(User.tier_id == tier_id).order_by(User.username)
        ).all()

    def add(
        self,
        email: str,
        username: str,
        password_hash: str,
        tier_id: uuid.UUID,
        referral_code: str,
        bio: str | None = None,
        email_verified: bool = False,
    ) -> User:
        """Add a user together with the 1:1 rows every user must have."""
        user = User(
            email=email,
            username=username,
            password_hash=password_hash,
            tier_id=tier_id,
            bio=bio,
            email_verified=email_verified,
            referral_code=referral_code,
        )
        user.points_account = PointsAccount()
        user.login_streak = LoginStreak()
        user.settings = UserSettings()
        self.session.add(user)
        self.session.flush()
        return user

    def update(
        self,
        user: User,
        email: str,
        username: str,
        tier_id: uuid.UUID,
        bio: str | None,
        email_verified: bool,
    ) -> User:
        user.email = email
        user.username = username
        user.tier_id = tier_id
        user.bio = bio
        user.email_verified = email_verified
        self.session.flush()
        return user

    def set_tier(self, user: User, tier: Tier) -> None:
        """users.tier_id caches the tier of the active subscription (free without one)."""
        user.tier = tier
        self.session.flush()

    def set_password_hash(self, user: User, password_hash: str) -> None:
        user.password_hash = password_hash
        self.session.flush()

    def update_settings(self, user: User, dedup_enabled: bool) -> UserSettings:
        """Every user gets a settings row when created; one is added if it is missing."""
        if user.settings is None:
            user.settings = UserSettings()
        user.settings.dedup_enabled = dedup_enabled
        self.session.flush()
        return user.settings

    def soft_delete(self, user: User) -> None:
        """Mark the user as deleted. The row and everything linked to it are kept."""
        user.deleted_at = func.now()
        self.session.flush()
