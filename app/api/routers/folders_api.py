import uuid

from fastapi import APIRouter, status

from app.api.container import FolderServiceDep
from app.api.deps import CurrentUser
from app.schemas import FolderRequest, FolderResponse

router = APIRouter(prefix="/api", tags=["folders API"])


@router.get("/buckets/{bucket_id}/folders", response_model=list[FolderResponse])
def get_folders(bucket_id: uuid.UUID, folders: FolderServiceDep, user: CurrentUser):
    """All folders of the bucket (flat list, use parent_id to build the tree).
    404 if the bucket does not exist or the user has no access to it."""
    return [
        FolderResponse.model_validate(folder)
        for folder in folders.list_by_bucket(bucket_id, user.id)
    ]


@router.post(
    "/buckets/{bucket_id}/folders",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_folder(
    bucket_id: uuid.UUID,
    body: FolderRequest,
    folders: FolderServiceDep,
    user: CurrentUser,
):
    """Create a folder at the bucket root (parent_id null) or inside another folder.
    404 for an inaccessible bucket or an unknown parent, 409 if the name is taken."""
    folder = folders.create(
        bucket_id, user.id, name=body.name, parent_id=body.parent_id
    )
    return FolderResponse.model_validate(folder)


@router.put("/folders/{folder_id}", response_model=FolderResponse)
def update_folder(
    folder_id: uuid.UUID,
    body: FolderRequest,
    folders: FolderServiceDep,
    user: CurrentUser,
):
    """Replace name and parent: rename, move, or both (parent_id null = bucket root).
    400 for a move into its own subfolders, 403 if the user is not the bucket owner
    or the folder creator, 404 for an unknown folder or parent, 409 if the name is taken.
    """
    folder = folders.update(
        folder_id, user.id, name=body.name, parent_id=body.parent_id
    )
    return FolderResponse.model_validate(folder)


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_folder(
    folder_id: uuid.UUID, folders: FolderServiceDep, user: CurrentUser
) -> None:
    """Delete the folder with its subfolders. 403 if the user is not the bucket owner
    or the folder creator, 404 if it does not exist or the bucket is not accessible."""
    folders.delete(folder_id, user.id)
