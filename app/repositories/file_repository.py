import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, contains_eager, joinedload

from app.models import Bucket, File, FileStatus, User


class FileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _select_with_relations(self):
        """Files with their bucket, folder and uploader. Files in the buckets of
        soft-deleted users are left out, like the buckets themselves."""
        return (
            select(File)
            .join(File.bucket)
            .join(Bucket.owner)
            .where(User.deleted_at.is_(None))
            .options(
                contains_eager(File.bucket).contains_eager(Bucket.owner),
                joinedload(File.folder),
                joinedload(File.uploader),
            )
        )

    def get_all(self) -> Sequence[File]:
        stmt = self._select_with_relations().order_by(File.filename)
        return self.session.scalars(stmt).all()

    def get_by_id(self, file_id: uuid.UUID) -> File | None:
        stmt = self._select_with_relations().where(File.id == file_id)
        return self.session.scalar(stmt)

    def get_ready_in_folder(
        self, bucket_id: uuid.UUID, folder_id: uuid.UUID | None
    ) -> Sequence[File]:
        """Confirmed files directly in one folder (folder_id None = bucket root), by name."""
        stmt = (
            select(File)
            .where(
                File.bucket_id == bucket_id,
                File.folder_id.is_not_distinct_from(folder_id),
                File.status == FileStatus.READY,
            )
            .order_by(File.filename)
        )
        return self.session.scalars(stmt).all()

    def get_ready_by_name(
        self, bucket_id: uuid.UUID, folder_id: uuid.UUID | None, filename: str
    ) -> File | None:
        """The confirmed file with this name in one folder (folder_id None = bucket root)."""
        stmt = select(File).where(
            File.bucket_id == bucket_id,
            File.folder_id.is_not_distinct_from(folder_id),
            File.filename == filename,
            File.status == FileStatus.READY,
        )
        return self.session.scalars(stmt).first()

    def pending_bytes_by_owner(self, owner_id: uuid.UUID, since: datetime) -> int:
        """Size of the uploads started after `since` and not confirmed yet, in the owner's
        personal buckets: space they may still take from the owner's quota."""
        stmt = (
            select(func.coalesce(func.sum(File.size_bytes), 0))
            .join(File.bucket)
            .where(
                Bucket.owner_id == owner_id,
                Bucket.is_shared.is_(False),
                File.status == FileStatus.PENDING,
                File.created_at >= since,
            )
        )
        return self.session.scalar(stmt) or 0

    def add(
        self,
        file_id: uuid.UUID,
        file_key: str,
        filename: str,
        size_bytes: int,
        bucket_id: uuid.UUID,
        uploader_id: uuid.UUID,
        mime_type: str | None = None,
        folder_id: uuid.UUID | None = None,
        is_public: bool = False,
        status: str = FileStatus.READY,
    ) -> File:
        file = File(
            id=file_id,
            file_key=file_key,
            filename=filename,
            size_bytes=size_bytes,
            bucket_id=bucket_id,
            uploader_id=uploader_id,
            mime_type=mime_type,
            folder_id=folder_id,
            is_public=is_public,
            status=status,
        )
        self.session.add(file)
        self.session.flush()
        return file

    def mark_ready(
        self, file_id: uuid.UUID, mime_type: str | None, content_hash: str
    ) -> bool:
        """Pending -> ready in a single UPDATE. Of two confirms running at the same time
        only one changes the row; False means the file was not pending anymore."""
        result = self.session.execute(
            update(File)
            .where(File.id == file_id, File.status == FileStatus.PENDING)
            .values(
                status=FileStatus.READY, mime_type=mime_type, content_hash=content_hash
            )
        )
        return result.rowcount == 1

    def update(
        self,
        file: File,
        filename: str,
        folder_id: uuid.UUID | None,
        is_public: bool,
    ) -> File:
        file.filename = filename
        file.folder_id = folder_id
        file.is_public = is_public
        self.session.flush()
        return file

    def delete(self, file: File) -> None:
        self.session.delete(file)
        self.session.flush()

    def get_by_bucket(self, bucket_id: uuid.UUID) -> Sequence[File]:
        """Every file of the bucket, uploads in progress included."""
        stmt = select(File).where(File.bucket_id == bucket_id)
        return self.session.scalars(stmt).all()

    def get_in_folders(self, folder_ids: Sequence[uuid.UUID]) -> Sequence[File]:
        """Every file directly in one of the folders, uploads in progress included."""
        stmt = select(File).where(File.folder_id.in_(folder_ids))
        return self.session.scalars(stmt).all()

    def keys_in_use(self, keys: Sequence[str]) -> set[str]:
        """The object keys, out of `keys`, that some file row still points to."""
        if not keys:
            return set()
        stmt = select(File.file_key).where(File.file_key.in_(keys)).distinct()
        return set(self.session.scalars(stmt).all())

    def delete_many(self, file_ids: Sequence[uuid.UUID]) -> None:
        """One DELETE for all of them; their shares go too (ON DELETE CASCADE)."""
        if file_ids:
            self.session.execute(delete(File).where(File.id.in_(file_ids)))
