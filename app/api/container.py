from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.repositories import UserRepository
from app.repositories.interfaces import UserRepositoryProtocol
from app.services import AuthService, BucketService, FileService, UserService

# Unit of work of the request (one SQLAlchemy session, closed when the request ends).
DbSession = Annotated[Session, Depends(get_db)]


# Repositories (data access layer)


def get_user_repository(session: DbSession) -> UserRepositoryProtocol:
    return UserRepository(session)


UserRepositoryDep = Annotated[UserRepositoryProtocol, Depends(get_user_repository)]


# Services (business layer)


def get_user_service(session: DbSession) -> UserService:
    return UserService(session)


def get_auth_service(session: DbSession) -> AuthService:
    return AuthService(session)


def get_bucket_service(session: DbSession) -> BucketService:
    return BucketService(session)


def get_file_service(session: DbSession) -> FileService:
    return FileService(session)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
BucketServiceDep = Annotated[BucketService, Depends(get_bucket_service)]
FileServiceDep = Annotated[FileService, Depends(get_file_service)]
