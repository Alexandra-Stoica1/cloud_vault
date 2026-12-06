import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.api.container import BucketServiceDep, UserServiceDep
from app.api.deps import get_current_admin, templates
from app.schemas import BucketViewModel
from app.services import ServiceError, UserService

# Server-rendered pages. Business rules live in BucketService (shared with /api/buckets).
# Admins only: every page requires an admin session (see /login).
router = APIRouter(
    prefix="/buckets", tags=["buckets"], dependencies=[Depends(get_current_admin)]
)


def render_form(
    request: Request,
    users: UserService,
    view: str,
    model: BucketViewModel,
    error: str | None = None,
):
    context = {"model": model, "users": users.list_all(), "error": error}
    return templates.TemplateResponse(
        request, view, context, status_code=400 if error else 200
    )


@router.get("")
def index(request: Request, buckets: BucketServiceDep):
    model = [BucketViewModel.from_entity(bucket) for bucket in buckets.list_all()]
    return templates.TemplateResponse(request, "buckets/index.html", {"model": model})


@router.get("/create")
def create(request: Request, users: UserServiceDep):
    return render_form(request, users, "buckets/create.html", BucketViewModel())


@router.post("/create")
def create_post(
    request: Request,
    buckets: BucketServiceDep,
    users: UserServiceDep,
    # Parameters without a default must come first.
    owner_id: Annotated[uuid.UUID, Form()],
    name: str = Form(...),
    description: str = Form(""),
    is_shared: bool = Form(False),
):
    model = BucketViewModel(
        name=name.strip(),
        owner_id=owner_id,
        description=description.strip() or None,
        is_shared=is_shared,
    )
    try:
        bucket = buckets.create(
            owner_id=owner_id,
            name=model.name,
            description=model.description,
            is_shared=model.is_shared,
        )
    except ServiceError as error:
        return render_form(request, users, "buckets/create.html", model, error.message)
    return RedirectResponse(f"/buckets/{bucket.id}", status_code=303)


@router.get("/{bucket_id}")
def details(request: Request, bucket_id: uuid.UUID, buckets: BucketServiceDep):
    model = BucketViewModel.from_entity(buckets.get(bucket_id))
    return templates.TemplateResponse(request, "buckets/details.html", {"model": model})


@router.get("/{bucket_id}/edit")
def edit(
    request: Request,
    bucket_id: uuid.UUID,
    buckets: BucketServiceDep,
    users: UserServiceDep,
):
    model = BucketViewModel.from_entity(buckets.get(bucket_id))
    return render_form(request, users, "buckets/edit.html", model)


@router.post("/{bucket_id}/edit")
def edit_post(
    request: Request,
    bucket_id: uuid.UUID,
    buckets: BucketServiceDep,
    users: UserServiceDep,
    name: str = Form(...),
    description: str = Form(""),
):
    # Owner and shared flag are fixed after creation; only name and description can change.
    model = BucketViewModel.from_entity(buckets.get(bucket_id))
    model.name = name.strip()
    model.description = description.strip() or None
    try:
        buckets.update(bucket_id, name=model.name, description=model.description)
    except ServiceError as error:
        return render_form(request, users, "buckets/edit.html", model, error.message)
    return RedirectResponse(f"/buckets/{bucket_id}", status_code=303)


@router.get("/{bucket_id}/delete")
def delete(request: Request, bucket_id: uuid.UUID, buckets: BucketServiceDep):
    model = BucketViewModel.from_entity(buckets.get(bucket_id))
    folder_count, file_count = buckets.count_contents(bucket_id)
    context = {"model": model, "folder_count": folder_count, "file_count": file_count}
    return templates.TemplateResponse(request, "buckets/delete.html", context)


@router.post("/{bucket_id}/delete")
def delete_post(bucket_id: uuid.UUID, buckets: BucketServiceDep):
    buckets.delete(bucket_id)
    return RedirectResponse("/buckets", status_code=303)
