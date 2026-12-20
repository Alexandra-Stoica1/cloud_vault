from fastapi import APIRouter, status

from app.api.container import UserServiceDep
from app.api.deps import CurrentUser
from app.schemas import UserSettingsRequest, UserSettingsResponse

router = APIRouter(prefix="/api/users/me", tags=["users API"])


@router.get("/settings", response_model=UserSettingsResponse)
def get_my_settings(users: UserServiceDep, user: CurrentUser):
    """The preferences of the signed-in user (deduplication is off by default)."""
    return UserSettingsResponse.model_validate(users.get_settings(user))


@router.put("/settings", response_model=UserSettingsResponse)
def update_my_settings(
    body: UserSettingsRequest, users: UserServiceDep, user: CurrentUser
):
    """Replace the preferences. With deduplication on, an upload with the same content
    as one of the user's files reuses its stored object and is marked as a duplicate;
    it still counts toward the storage quota with its full size."""
    return UserSettingsResponse.model_validate(
        users.update_settings(user, body.dedup_enabled)
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_account(users: UserServiceDep, user: CurrentUser) -> None:
    """Delete the signed-in user's account, as the admin pages do: the buckets they
    own are deleted with their files, they leave the other shared buckets, every
    session is revoked and the account is soft-deleted. 400 for the last active
    administrator."""
    users.delete_own_account(user)
