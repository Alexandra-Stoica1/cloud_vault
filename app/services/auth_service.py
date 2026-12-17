import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.config import get_settings
from app.core.security import (
    ADMIN_SESSION_TOKEN,
    create_access_token,
    dummy_password_hash,
    generate_token,
    hash_token,
    verify_password,
)
from app.events import EventPublisherProtocol, UserLoggedIn
from app.models import User
from app.repositories.interfaces import (
    RefreshTokenRepositoryProtocol,
    UnitOfWork,
    UserRepositoryProtocol,
)
from app.services.exceptions import AuthenticationError, PermissionDeniedError
from app.services.subscription_service import SubscriptionService
from app.services.user_service import UserService

logger = logging.getLogger(__name__)

INVALID_CREDENTIALS = "Invalid email or password."
INVALID_REFRESH_TOKEN = "Invalid or expired refresh token."
NOT_AN_ADMIN = "This account is not an administrator."


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int  # access token lifetime, in seconds


class AuthService:
    def __init__(
        self,
        session: UnitOfWork,
        users: UserRepositoryProtocol,
        refresh_tokens: RefreshTokenRepositoryProtocol,
        user_service: UserService,
        subscription_service: SubscriptionService,
        events: EventPublisherProtocol,
    ) -> None:
        """The dependencies are injected by the container (app/api/container.py)."""
        self.session = session
        self.users = users
        self.refresh_tokens = refresh_tokens
        self.user_service = user_service
        self.subscription_service = subscription_service
        self.events = events

    def register(self, email: str, username: str, password: str) -> User:
        """Create a free account. Raises ConflictError if the email or username is taken."""
        return self.user_service.create(email, username, password)

    def login(self, email: str, password: str) -> TokenPair:
        user = self._authenticate(email, password)
        # An expired plan ends here, in the same transaction as the new tokens.
        self.subscription_service.end_if_expired(user)
        tokens = self._issue_tokens(user)
        self.session.commit()

        logger.info("User %s signed in", user.id)
        self.events.publish(UserLoggedIn(user.id, datetime.now(UTC)))
        return tokens

    def admin_login(self, email: str, password: str) -> tuple[str, int]:
        """Check an administrator's credentials and return a session token for the
        HTML pages and its lifetime in seconds.
        """
        user = self._authenticate(email, password)
        if not user.is_admin:
            logger.warning("User %s tried to sign in to the admin pages", user.id)
            raise PermissionDeniedError(NOT_AN_ADMIN)
        logger.info("Admin %s signed in to the admin pages", user.id)
        return create_access_token(
            user.id,
            token_type=ADMIN_SESSION_TOKEN,
            expires_in=get_settings().admin_session_expire_minutes * 60,
        )

    def refresh(self, refresh_token: str) -> TokenPair:
        stored = self.refresh_tokens.get_by_hash(hash_token(refresh_token))
        if stored is None:
            raise AuthenticationError(INVALID_REFRESH_TOKEN)
        if stored.revoked:
            # A revoked token was used again: it may have been stolen. Log the user out everywhere.
            self.refresh_tokens.revoke_all_for_user(stored.user_id)
            self.session.commit()
            logger.warning(
                "A revoked refresh token was reused; all sessions of user %s were revoked",
                stored.user_id,
            )
            raise AuthenticationError(INVALID_REFRESH_TOKEN)
        if stored.expires_at <= datetime.now(UTC):
            raise AuthenticationError(INVALID_REFRESH_TOKEN)
        if stored.user.is_deleted:
            raise AuthenticationError(INVALID_REFRESH_TOKEN)

        # Rotation: the old refresh token can no longer be used.
        self.refresh_tokens.revoke(stored)
        # An expired plan ends here too, not only at the next sign-in: clients refresh
        # every few minutes, while a refresh token lives for days.
        self.subscription_service.end_if_expired(stored.user)
        tokens = self._issue_tokens(stored.user)
        self.session.commit()
        logger.debug("Tokens refreshed for user %s", stored.user_id)
        # A client that stays signed in renews its session instead of signing in again.
        self.events.publish(UserLoggedIn(stored.user_id, datetime.now(UTC)))
        return tokens

    def logout(self, refresh_token: str) -> None:
        """Revoke the refresh token. Unknown or already revoked tokens are ignored."""
        stored = self.refresh_tokens.get_by_hash(hash_token(refresh_token))
        if stored is not None and not stored.revoked:
            self.refresh_tokens.revoke(stored)
            logger.info("User %s signed out", stored.user_id)
            self.session.commit()

    def _authenticate(self, email: str, password: str) -> User:
        user = self.users.get_by_email(email.lower())
        # Always run one password check, so unknown e-mails are not faster to reject.
        password_hash = user.password_hash if user else dummy_password_hash()
        if not verify_password(password, password_hash) or user is None:
            if user is None:
                logger.info("Sign-in failed: unknown e-mail")
            else:
                logger.info("Sign-in failed for user %s: wrong password", user.id)
            raise AuthenticationError(INVALID_CREDENTIALS)
        return user

    def _issue_tokens(self, user: User) -> TokenPair:
        access_token, expires_in = create_access_token(user.id)
        refresh_token = generate_token()
        expires_at = datetime.now(UTC) + timedelta(
            days=get_settings().refresh_token_expire_days
        )
        self.refresh_tokens.add(user.id, hash_token(refresh_token), expires_at)
        return TokenPair(access_token, refresh_token, expires_in)
