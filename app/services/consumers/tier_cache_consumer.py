import logging

from app.core.cache import CacheProtocol
from app.events import TierEvent
from app.services.tier_service import CACHE_PREFIX

logger = logging.getLogger(__name__)


class TierCacheConsumer:
    """Drops the cached plans after any change, so the next read loads them again from
    the database. It runs twice: in the request that made the change, so this instance
    is right even while RabbitMQ is down, and from RabbitMQ in every instance, for the
    changes made through another one. Clearing twice does no harm."""

    execution_priority = 1

    def __init__(self, cache: CacheProtocol) -> None:
        self.cache = cache

    def handle(self, event: TierEvent) -> None:
        self.clear()

    def clear(self) -> None:
        self.cache.delete_prefix(CACHE_PREFIX)
        logger.debug("Tier cache cleared")
