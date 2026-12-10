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


@router.post("/files/{file_id}/confirm", response_model=FileResponse)
def confirm_upload(file_id: uuid.UUID, files: FileServiceDep, user: CurrentUser):
    """Last step of an upload, after the file was uploaded to MinIO: the file becomes
    ready. Calling it again for a ready file returns the file unchanged.
    400 if the file was not uploaded yet, the upload expired, or the content breaks a
    rule (the upload is then removed and must be started again); 404 if the file does
    not exist or the user did not upload it; 409 if the name was taken in the meantime;
    503 if the file storage is not available.
    """
    return FileResponse.model_validate(files.confirm_upload(file_id, user.id))
