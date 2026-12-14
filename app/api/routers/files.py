import os
import uuid
from pathlib import PureWindowsPath
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import ValidationError

from app.api.container import (
    BucketServiceDep,
    FileServiceDep,
    UploadServiceDep,
    UserServiceDep,
)
from app.api.deps import get_current_admin, templates
from app.schemas import FileUpdateRequest, FileUploadRequest, FileViewModel
from app.services import BucketService, FileService, ServiceError, UserService

# Server-rendered pages. Business rules live in FileService.
# Admins only: every page requires an admin session (see /login).
router = APIRouter(
    prefix="/files", tags=["files"], dependencies=[Depends(get_current_admin)]
)


def parse_folder_id(value: str) -> uuid.UUID | None:
    """The folder select sends an empty string for "no folder"."""
    return uuid.UUID(value) if value else None


def file_size(upload: UploadFile) -> int:
    """Size of the received file: FastAPI keeps it in a temporary file, read from 0."""
    upload.file.seek(0, os.SEEK_END)
    size = upload.file.tell()
    upload.file.seek(0)
    return size


def render_form(
    request: Request,
    view: str,
    model: FileViewModel,
    files: FileService,
    buckets: BucketService,
    users: UserService,
    error: str | None = None,
):
    # When editing, a file can only move between folders of its own bucket.
    folder_bucket_id = model.bucket_id if view == "files/edit.html" else None
    context = {
        "model": model,
        "buckets": buckets.list_all(),
        "folders": files.list_folders(folder_bucket_id),
        "users": users.list_all(),
        "error": error,
    }
    return templates.TemplateResponse(
        request, view, context, status_code=400 if error else 200
    )


@router.get("")
def index(request: Request, files: FileServiceDep):
    model = [FileViewModel.from_entity(file) for file in files.list_all()]
    return templates.TemplateResponse(request, "files/index.html", {"model": model})


@router.get("/create")
def create(
    request: Request,
    files: FileServiceDep,
    buckets: BucketServiceDep,
    users: UserServiceDep,
):
    return render_form(
        request, "files/create.html", FileViewModel(), files, buckets, users
    )


@router.post("/create")
def create_post(
    request: Request,
    files: FileServiceDep,
    uploads: UploadServiceDep,
    buckets: BucketServiceDep,
    users: UserServiceDep,
    # Parameters without a default must come first.
    bucket_id: Annotated[uuid.UUID, Form()],
    uploader_id: Annotated[uuid.UUID, Form()],
    upload: Annotated[UploadFile, File()],
    filename: str = Form(""),
    folder_id: str = Form(""),
    is_public: bool = Form(False),
):
    # Without a name in the form the file keeps its own (some browsers send a full path).
    name = filename.strip() or PureWindowsPath(upload.filename or "").name
    model = FileViewModel(
        filename=filename.strip(),
        bucket_id=bucket_id,
        uploader_id=uploader_id,
        folder_id=parse_folder_id(folder_id),
        is_public=is_public,
    )

    def form_error(message: str):
        return render_form(
            request, "files/create.html", model, files, buckets, users, message
        )

    if not upload.filename:
        return form_error("Choose a file to upload.")
    # Same validation as POST /api/buckets/{bucket_id}/files/uploads.
    try:
        checked = FileUploadRequest(
            filename=name,
            size_bytes=file_size(upload),
            content_type=upload.content_type,
            folder_id=model.folder_id,
        )
    except ValidationError as error:
        return form_error(error.errors()[0]["msg"].removeprefix("Value error, "))

    try:
        file = uploads.upload_for_user(
            bucket_id=bucket_id,
            uploader_id=uploader_id,
            filename=checked.filename,
            content=upload.file,
            size_bytes=checked.size_bytes,
            content_type=checked.content_type,
            folder_id=checked.folder_id,
            is_public=is_public,
        )
    except ServiceError as error:
        return form_error(error.message)
    return RedirectResponse(f"/files/{file.id}", status_code=303)


@router.get("/{file_id}")
def details(request: Request, file_id: uuid.UUID, files: FileServiceDep):
    model = FileViewModel.from_entity(files.get(file_id))
    return templates.TemplateResponse(request, "files/details.html", {"model": model})


@router.get("/{file_id}/edit")
def edit(
    request: Request,
    file_id: uuid.UUID,
    files: FileServiceDep,
    buckets: BucketServiceDep,
    users: UserServiceDep,
):
    model = FileViewModel.from_entity(files.get(file_id))
    return render_form(request, "files/edit.html", model, files, buckets, users)


@router.post("/{file_id}/edit")
def edit_post(
    request: Request,
    file_id: uuid.UUID,
    files: FileServiceDep,
    buckets: BucketServiceDep,
    users: UserServiceDep,
    filename: str = Form(...),
    folder_id: str = Form(""),
    is_public: bool = Form(False),
):
    # Bucket, uploader and size are fixed after upload.
    model = FileViewModel.from_entity(files.get(file_id))
    model.filename = filename.strip()
    model.folder_id = parse_folder_id(folder_id)
    model.is_public = is_public

    def form_error(message: str):
        return render_form(
            request, "files/edit.html", model, files, buckets, users, message
        )

    # Same validation as PUT /api/files/{file_id}.
    try:
        checked = FileUpdateRequest(filename=model.filename, folder_id=model.folder_id)
    except ValidationError as error:
        return form_error(error.errors()[0]["msg"].removeprefix("Value error, "))

    try:
        files.update(
            file_id,
            filename=checked.filename,
            folder_id=checked.folder_id,
            is_public=model.is_public,
        )
    except ServiceError as error:
        return form_error(error.message)
    return RedirectResponse(f"/files/{file_id}", status_code=303)


@router.get("/{file_id}/delete")
def delete(request: Request, file_id: uuid.UUID, files: FileServiceDep):
    model = FileViewModel.from_entity(files.get(file_id))
    return templates.TemplateResponse(request, "files/delete.html", {"model": model})


@router.post("/{file_id}/delete")
def delete_post(file_id: uuid.UUID, files: FileServiceDep):
    files.delete(file_id)
    return RedirectResponse("/files", status_code=303)
