import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, contains_eager

from app.models import Bucket, Folder, User


class FolderRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_all(self) -> Sequence[Folder]:
        """Folders of every bucket, except the buckets of soft-deleted users."""
        stmt = (
            select(Folder)
            .join(Folder.bucket)
            .join(Bucket.owner)
            .where(User.deleted_at.is_(None))
            .options(contains_eager(Folder.bucket))
            .order_by(Folder.name)
        )
        return self.session.scalars(stmt).all()

    def get_by_id(self, folder_id: uuid.UUID) -> Folder | None:
        return self.session.get(Folder, folder_id)

    def get_by_bucket(self, bucket_id: uuid.UUID) -> Sequence[Folder]:
        stmt = select(Folder).where(Folder.bucket_id == bucket_id).order_by(Folder.name)
        return self.session.scalars(stmt).all()

    def get_by_name(
        self, bucket_id: uuid.UUID, parent_id: uuid.UUID | None, name: str
    ) -> Folder | None:
        """The folder with this name on one level (parent_id None = bucket root)."""
        stmt = select(Folder).where(
            Folder.bucket_id == bucket_id,
            Folder.parent_id.is_not_distinct_from(parent_id),
            Folder.name == name,
        )
        return self.session.scalars(stmt).first()

    def add(
        self,
        bucket_id: uuid.UUID,
        parent_id: uuid.UUID | None,
        name: str,
        created_by: uuid.UUID,
    ) -> Folder:
        folder = Folder(
            bucket_id=bucket_id, parent_id=parent_id, name=name, created_by=created_by
        )
        self.session.add(folder)
        self.session.flush()
        return folder

    def update(self, folder: Folder, name: str, parent_id: uuid.UUID | None) -> Folder:
        folder.name = name
        folder.parent_id = parent_id
        self.session.flush()
        return folder

    def delete(self, folder: Folder) -> None:
        """The subfolders are deleted by the database (ON DELETE CASCADE)."""
        self.session.delete(folder)
        self.session.flush()