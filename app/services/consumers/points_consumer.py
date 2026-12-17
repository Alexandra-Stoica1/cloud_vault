from app.events import DedupEnabled, FileUploaded, UserLoggedIn
from app.services.points_service import PointsService

type PointsEvent = FileUploaded | UserLoggedIn | DedupEnabled


class PointsConsumer:
    """Gives the points of the bonus rules for what the user does. The rules are in
    PointsService; a failure here does not undo the user's action."""

    execution_priority = 1

    def __init__(self, points: PointsService) -> None:
        self.points = points

    def handle(self, event: PointsEvent) -> None:
        match event:
            case FileUploaded():
                self.points.reward_upload(
                    event.user_id, event.file_id, event.mime_type, event.content_hash
                )
            case UserLoggedIn():
                self.points.record_login(event.user_id, event.logged_in_at)
            case DedupEnabled():
                self.points.reward_dedup_enabled(event.user_id)
