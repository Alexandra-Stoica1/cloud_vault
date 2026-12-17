from dataclasses import dataclass

from app.models import File
from app.storage import PresignedUpload


@dataclass(frozen=True)
class StartedUpload:
    file: File
    upload: PresignedUpload
