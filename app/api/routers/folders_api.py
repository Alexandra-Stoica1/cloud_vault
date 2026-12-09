import uuid

from fastapi import APIRouter

from app.api.container import FolderServiceDep
from app.api.deps import CurrentUser
from app.schemas import FolderResponse

router = APIRouter(prefix="/api", tags=["folders API"])


@router.get("/buckets/{bucket_id}/folders", response_model=list[FolderResponse])
def get_folders(bucket_id: uuid.UUID, folders: FolderServiceDep, user: CurrentUser):
    """All folders of the bucket (flat list, use parent_id to build the tree).
    404 if the bucket does not exist or the user has no access to it."""
    return [
        FolderResponse.model_validate(folder)
        for folder in folders.list_by_bucket(bucket_id, user.id)
    ]
