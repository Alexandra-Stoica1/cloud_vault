from fastapi import APIRouter, status

from app.api.container import AuthServiceDep
from app.api.deps import CurrentUser
from app.schemas import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services import TokenPair

router = APIRouter(prefix="/api/auth", tags=["auth"])


def to_token_response(tokens: TokenPair) -> TokenResponse:
    return TokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )


@router.post(
    "/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED
)
def register(body: RegisterRequest, auth: AuthServiceDep):
    """Create an account. Returns 409 if the email or username is taken."""
    user = auth.register(body.email, body.username, body.password)
    return UserResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, auth: AuthServiceDep):
    """Exchange email and password for an access token and a refresh token."""
    return to_token_response(auth.login(body.email, body.password))


@router.post("/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, auth: AuthServiceDep):
    """Exchange a valid refresh token for a new token pair (the old one is revoked)."""
    return to_token_response(auth.refresh(body.refresh_token))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: LogoutRequest, auth: AuthServiceDep) -> None:
    """Revoke the refresh token. Always returns 204."""
    auth.logout(body.refresh_token)


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser):
    """Return the user identified by the access token (Authorization: Bearer ...)."""
    return UserResponse.model_validate(user)
