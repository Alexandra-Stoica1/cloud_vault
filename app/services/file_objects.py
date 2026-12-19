import uuid

from app.models import File, FileStatus


def build_file_key(file_id: uuid.UUID) -> str:
    """Object key of a confirmed file. Built from the id: renaming or moving the file never
    moves its object, and two files with the same name never collide. A duplicate gets the
    key of the file it copies instead."""
    return f"files/{file_id}"


def build_upload_key(file_id: uuid.UUID) -> str:
    """Where an upload lands before it is confirmed; then it is copied to its file_key."""
    return f"uploads/{file_id}"


def stored_key(file: File) -> str:
    """Where the content of the file is now: files/ once confirmed, uploads/ before."""
    if file.status == FileStatus.READY:
        return file.file_key
    return build_upload_key(file.id)
