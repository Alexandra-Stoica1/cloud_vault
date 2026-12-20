from app.events import TierEvent
from app.messaging import TIER_EVENTS_EXCHANGE, EventBroadcasterProtocol


class TierEventForwarder:
    """Sends the event on to every running instance of the API, so each of them clears
    its own cached plans (see TierCacheConsumer). This instance has already cleared its
    own in the request."""

    execution_priority = 0

    def __init__(self, broadcaster: EventBroadcasterProtocol) -> None:
        self.broadcaster = broadcaster

    def handle(self, event: TierEvent) -> None:
        self.broadcaster.broadcast(TIER_EVENTS_EXCHANGE, event)
