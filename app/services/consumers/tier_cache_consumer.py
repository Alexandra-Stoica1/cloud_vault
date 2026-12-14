import logging

from app.core.cache import CacheProtocol
from app.events import TierEvent
from app.services.tier_service import CACHE_PREFIX

logger = logging.getLogger(__name__)


class TierCacheConsumer:
    """Drops the cached plans after any change, so the next read loads them again from
    the database. Runs after the commit, so a concurrent read cannot cache the old data
    again."""

    execution_priority = 1

    def __init__(self, cache: CacheProtocol) -> None:
        self.cache = cache

    def handle(self, event: TierEvent) -> None:
        self.cache.delete_prefix(CACHE_PREFIX)
        logger.debug("Tier cache cleared after %s", type(event).__name__)
