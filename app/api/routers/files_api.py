import uuid

from fastapi import APIRouter, status

from app.api.container import FileServiceDep, UploadServiceDep
from app.api.deps import CurrentUser
from app.schemas import (
    FileResponse,
    FileUpdateRequest,
    FileUploadRequest,
    FileUploadResponse,
    PresignedDownloadResponse,
    PresignedUploadResponse,
)

router = APIRouter(prefix="/api", tags=["files API"])


@router.get("/buckets/{bucket_id}/files", response_model=list[FileResponse])
def get_files(
    bucket_id: uuid.UUID,
    files: FileServiceDep,
    user: CurrentUser,
    folder_id: uuid.UUID | None = None,
):
    """The files directly in one folder, sorted by name; without folder_id, the files at
    the bucket root. Uploads that are not confirmed yet are not listed.
    400 for a folder of another bucket; 404 for an inaccessible bucket or an unknown folder.
    """
    return [
        FileResponse.model_validate(file)
        for file in files.list_in_folder(bucket_id, user.id, folder_id)
    ]


@router.post(
    "/buckets/{bucket_id}/files/uploads",
    response_model=FileUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_upload(
    bucket_id: uuid.UUID,
    body: FileUploadRequest,
    uploads: UploadServiceDep,
    user: CurrentUser,
):
    """Step 1 of an upload. The file is saved as pending; the browser then POSTs
    upload.fields and the file to upload.url, and calls confirm.
    400 for a blocked type, a size over the limit or the quota, or a folder of another
    bucket; 404 for an inaccessible bucket or an unknown folder; 409 if the name is taken.
    """
    started = uploads.start_upload(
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
def confirm_upload(file_id: uuid.UUID, uploads: UploadServiceDep, user: CurrentUser):
    """Last step of an upload, after the file was uploaded to MinIO: the file becomes
    ready. Calling it again for a ready file returns the file unchanged.
    400 if the file was not uploaded yet, the upload expired, or the content breaks a
    rule (the upload is then removed and must be started again); 404 if the file does
    not exist or the user did not upload it; 409 if the name was taken in the meantime;
    503 if the file storage is not available.
    """
    return FileResponse.model_validate(uploads.confirm_upload(file_id, user.id))


@router.get("/files/{file_id}/download", response_model=PresignedDownloadResponse)
def download_file(
    file_id: uuid.UUID,
    files: FileServiceDep,
    user: CurrentUser,
    inline: bool = False,
):
    """A short-lived link (download_url_expires_seconds) to the file in MinIO. Without
    inline it downloads the file under its original name. With inline=true, images, PDFs,
    video and audio open in the browser; other types are still downloaded, and the
    response says which one it is (inline). 404 if the file does not exist, is not
    confirmed yet, or the user has no access to its bucket.
    """
    return PresignedDownloadResponse.model_validate(
        files.get_download(file_id, user.id, inline=inline)
    )


@router.put("/files/{file_id}", response_model=FileResponse)
def update_file(
    file_id: uuid.UUID,
    body: FileUpdateRequest,
    files: FileServiceDep,
    user: CurrentUser,
):
    """Replace name and folder: rename, move, or both (folder_id null = bucket root).
    The stored content does not change. 400 for a blocked extension or a folder of
    another bucket; 403 if the user is not the bucket owner or the uploader; 404 for an
    unknown or unconfirmed file, an inaccessible bucket or an unknown folder; 409 if the
    name is taken in the target folder.
    """
    file = files.update_own(
        file_id, user.id, filename=body.filename, folder_id=body.folder_id
    )
    return FileResponse.model_validate(file)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(file_id: uuid.UUID, files: FileServiceDep, user: CurrentUser) -> None:
    """Delete the file and its content, or cancel an upload that is not confirmed yet.
    403 if the user is not the bucket owner or the uploader; 404 if the file does not
    exist, the user has no access to its bucket, or it is someone else's upload in
    progress.
    """
    files.delete_own(file_id, user.id)
