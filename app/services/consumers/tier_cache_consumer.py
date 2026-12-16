import logging

from app.core.cache import CacheProtocol
from app.events import TierEvent
from app.services.tier_service import CACHE_PREFIX

logger = logging.getLogger(__name__)


class TierCacheConsumer:
    """Drops the cached plans of this instance after any change, so the next read loads
    them again from the database. It gets the events from RabbitMQ, not from the
    in-process publisher: the change may have been made through another instance."""

    execution_priority = 1

    def __init__(self, cache: CacheProtocol) -> None:
        self.cache = cache

    def handle(self, event: TierEvent) -> None:
        self.clear()

    def clear(self) -> None:
        self.cache.delete_prefix(CACHE_PREFIX)
        logger.debug("Tier cache cleared")
