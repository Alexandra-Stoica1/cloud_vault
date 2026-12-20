import logging
import secrets
import uuid
from collections.abc import Sequence
from typing import NoReturn

from sqlalchemy.exc import IntegrityError

from app.core.security import hash_password
from app.events import DedupEnabled, EventPublisherProtocol
from app.models import Tier, TierType, User, UserSettings
from app.repositories.interfaces import (
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
    RefreshTokenRepositoryProtocol,
    TierRepositoryProtocol,
    UnitOfWork,
    UserRepositoryProtocol,
)
from app.services.exceptions import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ServiceError,
)
from app.services.file_objects import stored_key
from app.services.stored_object_remover import StoredObjectRemover
from app.services.subscription_service import SubscriptionService

logger = logging.getLogger(__name__)

USER_NOT_FOUND = "User not found."
EMAIL_TAKEN = "A user with this email already exists."
USERNAME_TAKEN = "A user with this username already exists."
TIER_NOT_FOUND = "The selected tier does not exist."
CANNOT_DELETE_SELF = "You cannot delete your own account."
LAST_ADMIN = "This is the only administrator, so the account cannot be deleted."
# The same limits as the API's registration (RegisterRequest).
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
PASSWORD_LENGTH = (
    f"The password must have between {PASSWORD_MIN_LENGTH} and "
    f"{PASSWORD_MAX_LENGTH} characters."
)

# Database constraint name -> error raised when a concurrent request wins the race.
CONSTRAINT_ERRORS: dict[str, tuple[type[ServiceError], str]] = {
    "uq_users_email": (ConflictError, EMAIL_TAKEN),
    "uq_users_username": (ConflictError, USERNAME_TAKEN),
    "uq_users_referral_code": (
        ConflictError,
        "Could not generate a unique referral code. Please try again.",
    ),
    "fk_users_tier_id_tiers": (NotFoundError, TIER_NOT_FOUND),
}
DEFAULT_ERROR = (ConflictError, "The user could not be saved.")


def generate_referral_code() -> str:
    return secrets.token_hex(4).upper()


class UserService:
    def __init__(
        self,
        session: UnitOfWork,
        users: UserRepositoryProtocol,
        tiers: TierRepositoryProtocol,
        refresh_tokens: RefreshTokenRepositoryProtocol,
        buckets: BucketRepositoryProtocol,
        files: FileRepositoryProtocol,
        objects: StoredObjectRemover,
        subscription_service: SubscriptionService,
        events: EventPublisherProtocol,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.session = session
        self.users = users
        self.tiers = tiers
        self.refresh_tokens = refresh_tokens
        self.buckets = buckets
        self.files = files
        self.objects = objects
        self.subscription_service = subscription_service
        self.events = events

    def list_all(self) -> Sequence[User]:
        return self.users.get_all()

    def get(self, user_id: uuid.UUID) -> User:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise NotFoundError(USER_NOT_FOUND)
        return user

    def create(
        self,
        email: str,
        username: str,
        password: str,
        tier: str = TierType.FREE,
        bio: str | None = None,
        email_verified: bool = False,
    ) -> User:
        """Create a user with a unique referral code and the 1:1 rows every user needs.
        `tier` is the tier type, e.g. "free"."""
        email = email.lower()  # login looks e-mails up in lower case
        self._check_password(password)
        self._check_unique(email, username)
        new_tier = self._get_tier(tier)

        try:
            user = self.users.add(
                email=email,
                username=username,
                password_hash=hash_password(password),
                tier_id=new_tier.id,
                bio=bio,
                email_verified=email_verified,
                referral_code=generate_referral_code(),
            )
            # A paid plan chosen on the admin pages starts its subscription too.
            if new_tier.price_ron > 0:
                self.subscription_service.assign_plan(user, new_tier)
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(user)
        logger.info("User %s created on the %s tier", user.id, tier)
        return user

    def update(
        self,
        user_id: uuid.UUID,
        email: str,
        username: str,
        tier: str,
        bio: str | None,
        email_verified: bool,
        new_password: str | None = None,
    ) -> User:
        """Admin pages: change the user's data. `new_password` None keeps the current
        password. A new one signs the user out everywhere: their refresh tokens are
        revoked, and their access tokens stop working when they expire."""
        user = self.get(user_id)
        email = email.lower()
        if new_password is not None:
            self._check_password(new_password)
        self._check_unique(email, username, exclude_id=user.id)
        new_tier = self._get_tier(tier)

        try:
            # A new plan goes through the subscriptions, so users.tier_id never
            # disagrees with them. Raises BusinessRuleError if the user does not fit.
            if new_tier.id != user.tier_id:
                self.subscription_service.assign_plan(user, new_tier)
            self.users.update(
                user,
                email=email,
                username=username,
                tier_id=new_tier.id,
                bio=bio,
                email_verified=email_verified,
            )
            if new_password is not None:
                self.users.set_password_hash(user, hash_password(new_password))
                self.refresh_tokens.revoke_all_for_user(user.id)
            self.session.commit()
        except IntegrityError as error:
            self._raise_integrity_error(error)
        self.session.refresh(user)
        if new_password is not None:
            logger.info("User %s updated, with a new password", user.id)
        else:
            logger.info("User %s updated", user.id)
        return user

    def delete(
        self, user_id: uuid.UUID, acting_user_id: uuid.UUID | None = None
    ) -> None:
        """Admin pages: delete a user's account (see _delete_account).

        `acting_user_id` is the admin doing the delete, who cannot delete themselves.
        """
        user = self.get(user_id)  # 404 if it does not exist or is already deleted
        if acting_user_id is not None and user.id == acting_user_id:
            raise BusinessRuleError(CANNOT_DELETE_SELF)
        self._delete_account(user)
        logger.info("User %s deleted by %s", user.id, acting_user_id)

    def delete_own_account(self, user: User) -> None:
        """API: the signed-in user deletes their account (see _delete_account)."""
        self._delete_account(user)
        logger.info("User %s deleted their own account", user.id)

    def get_settings(self, user: User) -> UserSettings:
        """The user's preferences; the defaults when the user has no settings row."""
        return user.settings or UserSettings(dedup_enabled=False)

    def update_settings(self, user: User, dedup_enabled: bool) -> UserSettings:
        """API: turn deduplication on or off. It applies to the uploads confirmed from
        now on; files already uploaded stay as they are."""
        was_enabled = user.settings is not None and user.settings.dedup_enabled
        settings = self.users.update_settings(user, dedup_enabled)
        self.session.commit()
        self.session.refresh(settings)
        logger.info(
            "Deduplication %s by user %s",
            "enabled" if dedup_enabled else "disabled",
            user.id,
        )
        if dedup_enabled and not was_enabled:
            self.events.publish(DedupEnabled(user.id))
        return settings

    def _delete_account(self, user: User) -> None:
        """Delete an account the same way from the admin pages and the API.
        The buckets the user owns are deleted, with their files also removed from MinIO.
        The user leaves other shared buckets, where their files stay. Every session is
        revoked and the user is soft-deleted, so their history is kept.
        The last active administrator cannot be deleted (see _check_not_last_admin).
        """
        self._check_not_last_admin(user)
        owned = self.buckets.get_by_owner(user.id)
        # Read before the delete: the database removes the file rows with the buckets.
        keys = [
            stored_key(file)
            for bucket in owned
            for file in self.files.get_by_bucket(bucket.id)
        ]
        for bucket in owned:
            self.buckets.delete(bucket)
        self.buckets.remove_memberships(user.id)
        self.refresh_tokens.revoke_all_for_user(user.id)
        self.users.soft_delete(user)
        self.session.commit()
        self.objects.remove_unused(keys)

    def _check_not_last_admin(self, user: User) -> None:
        """At least one administrator must stay, or nobody could open the admin pages.
        The active administrators are locked until the commit, so two of them deleting
        each other at the same time are handled one after the other: the second one sees
        the first delete and is refused."""
        if not user.is_admin:
            return
        admin_ids = self.users.lock_active_admins()
        if user.id not in admin_ids:
            raise NotFoundError(USER_NOT_FOUND)  # deleted while waiting for the lock
        if len(admin_ids) == 1:
            raise BusinessRuleError(LAST_ADMIN)

    def _check_unique(
        self, email: str, username: str, exclude_id: uuid.UUID | None = None
    ) -> None:
        existing = self.users.get_by_email(email)
        if existing is not None and existing.id != exclude_id:
            raise ConflictError(EMAIL_TAKEN)
        existing = self.users.get_by_username(username)
        if existing is not None and existing.id != exclude_id:
            raise ConflictError(USERNAME_TAKEN)

    @staticmethod
    def _check_password(password: str) -> None:
        if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
            raise BusinessRuleError(PASSWORD_LENGTH)

    def _get_tier(self, tier_type: str) -> Tier:
        tier = self.tiers.get_by_type(tier_type)
        if tier is None:
            raise NotFoundError(TIER_NOT_FOUND)
        return tier

    def _raise_integrity_error(self, error: IntegrityError) -> NoReturn:
        """Another request saved the same email / username in the meantime."""
        self.session.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        error_class, message = CONSTRAINT_ERRORS.get(constraint, DEFAULT_ERROR)
        raise error_class(message) from error
