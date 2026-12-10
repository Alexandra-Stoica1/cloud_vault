import uuid

from fastapi import APIRouter, status

from app.api.container import FileServiceDep
from app.api.deps import CurrentUser
from app.schemas import (
    FileResponse,
    FileUploadRequest,
    FileUploadResponse,
    PresignedUploadResponse,
)

router = APIRouter(prefix="/api", tags=["files API"])


@router.post(
    "/buckets/{bucket_id}/files/uploads",
    response_model=FileUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_upload(
    bucket_id: uuid.UUID,
    body: FileUploadRequest,
    files: FileServiceDep,
    user: CurrentUser,
):
    """Step 1 of an upload. The file is saved as pending; the browser then POSTs
    upload.fields and the file to upload.url, and calls confirm.
    400 for a blocked type, a size over the limit or the quota, or a folder of another
    bucket; 404 for an inaccessible bucket or an unknown folder; 409 if the name is taken.
    """
    started = files.start_upload(
        bucket_id,
        user,
        filename=body.filename,
        size_bytes=body.size_bytes,
        content_type=body.content_type,
        folder_id=body.folder_id,
    )
    return FileUploadResponse(
        file=FileResponse.model_validate(started.file),
        upload=PresignedUploadResponse.model_validate(started.upload),
    )
