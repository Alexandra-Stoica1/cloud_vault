import uuid

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from app.api.container import TierServiceDep, UserServiceDep
from app.api.deps import CurrentAdmin, get_current_admin, templates
from app.schemas import UserViewModel
from app.services import BusinessRuleError, ServiceError, TierService

# Admins only: every page requires an admin session (see /login).
router = APIRouter(
    prefix="/users", tags=["users"], dependencies=[Depends(get_current_admin)]
)


def render_form(
    request: Request,
    tiers: TierService,
    view: str,
    model: UserViewModel,
    error: str | None = None,
):
    context = {"model": model, "tiers": tiers.list_all(), "error": error}
    return templates.TemplateResponse(
        request, view, context, status_code=400 if error else 200
    )


@router.get("")
def index(request: Request, users: UserServiceDep):
    model = [UserViewModel.model_validate(user) for user in users.list_all()]
    return templates.TemplateResponse(request, "users/index.html", {"model": model})


@router.get("/create")
def create(request: Request, tiers: TierServiceDep):
    return render_form(request, tiers, "users/create.html", UserViewModel())


@router.post("/create")
def create_post(
    request: Request,
    users: UserServiceDep,
    tiers: TierServiceDep,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    tier: str = Form(...),
    bio: str = Form(""),
    email_verified: bool = Form(False),
):
    model = UserViewModel(
        username=username.strip(),
        email=email.strip(),
        tier=tier,
        bio=bio.strip() or None,
        email_verified=email_verified,
    )
    try:
        user = users.create(
            email=model.email,
            username=model.username,
            password=password,
            tier=model.tier,
            bio=model.bio,
            email_verified=model.email_verified,
        )
    except ServiceError as error:
        return render_form(request, tiers, "users/create.html", model, error.message)
    return RedirectResponse(f"/users/{user.id}", status_code=303)


@router.get("/{user_id}")
def details(request: Request, user_id: uuid.UUID, users: UserServiceDep):
    model = UserViewModel.model_validate(users.get(user_id))
    return templates.TemplateResponse(request, "users/details.html", {"model": model})


@router.get("/{user_id}/edit")
def edit(
    request: Request,
    user_id: uuid.UUID,
    users: UserServiceDep,
    tiers: TierServiceDep,
):
    model = UserViewModel.model_validate(users.get(user_id))
    return render_form(request, tiers, "users/edit.html", model)


@router.post("/{user_id}/edit")
def edit_post(
    request: Request,
    user_id: uuid.UUID,
    users: UserServiceDep,
    tiers: TierServiceDep,
    username: str = Form(...),
    email: str = Form(...),
    tier: str = Form(...),
    bio: str = Form(""),
    email_verified: bool = Form(False),
    new_password: str = Form(""),
):
    users.get(user_id)  # 404 before showing the form again
    model = UserViewModel(
        id=user_id,
        username=username.strip(),
        email=email.strip(),
        tier=tier,
        bio=bio.strip() or None,
        email_verified=email_verified,
    )
    try:
        users.update(
            user_id,
            email=model.email,
            username=model.username,
            tier=model.tier,
            bio=model.bio,
            email_verified=model.email_verified,
            # Left empty: the password stays the same. Not stripped: spaces may be part of it.
            new_password=new_password or None,
        )
    except ServiceError as error:
        return render_form(request, tiers, "users/edit.html", model, error.message)
    return RedirectResponse(f"/users/{user_id}", status_code=303)


@router.get("/{user_id}/delete")
def delete(request: Request, user_id: uuid.UUID, users: UserServiceDep):
    model = UserViewModel.model_validate(users.get(user_id))
    return templates.TemplateResponse(request, "users/delete.html", {"model": model})


@router.post("/{user_id}/delete")
def delete_post(
    request: Request, user_id: uuid.UUID, users: UserServiceDep, admin: CurrentAdmin
):
    """Soft delete; the signed-in admin cannot delete their own account."""
    try:
        users.delete(user_id, acting_user_id=admin.id)
    except BusinessRuleError as error:
        model = UserViewModel.model_validate(users.get(user_id))
        context = {"model": model, "error": error.message}
        return templates.TemplateResponse(
            request, "users/delete.html", context, status_code=400
        )
    return RedirectResponse("/users", status_code=303)
