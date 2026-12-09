import logging
import uuid
from typing import NoReturn

from sqlalchemy.exc import IntegrityError

from app.core.cache import CacheProtocol
from app.models import Tier, TierType
from app.repositories.interfaces import TierRepositoryProtocol, UnitOfWork
from app.schemas.tier import TierRequest, TierResponse
from app.services.exceptions import BusinessRuleError, ConflictError, NotFoundError

logger = logging.getLogger(__name__)

TIER_NOT_FOUND = "Tier not found."
TYPE_TAKEN = "A tier with this type already exists."
FREE_TIER_FIXED = (
    "The free tier is the default for new users; it cannot be renamed or deleted."
)

# Every cache key of this service starts with the prefix, so a change can drop them all.
CACHE_PREFIX = "tiers:"
ALL_TIERS_KEY = f"{CACHE_PREFIX}all"


def tier_key(tier_id: uuid.UUID) -> str:
    return f"{CACHE_PREFIX}{tier_id}"


class TierService:
    """Subscription plans. Reads come from the cache when possible; every change clears
    the cached tiers, so the next read loads them again from the database."""

    def __init__(
        self,
        session: UnitOfWork,
        tiers: TierRepositoryProtocol,
        cache: CacheProtocol,
    ) -> None:
        self.session = session
        self.tiers = tiers
        self.cache = cache

    def list_all(self) -> tuple[TierResponse, ...]:
        """All tiers, cheapest first."""
        cached = self.cache.get(ALL_TIERS_KEY)
        if cached is not None:
            logger.debug("Cache hit: %s", ALL_TIERS_KEY)
            return cached
        logger.debug("Cache miss: %s, loading the tiers", ALL_TIERS_KEY)
        tiers = tuple(
            TierResponse.model_validate(tier) for tier in self.tiers.get_all()
        )
        self.cache.set(ALL_TIERS_KEY, tiers)
        return tiers

    def get(self, tier_id: uuid.UUID) -> TierResponse:
        key = tier_key(tier_id)
        cached = self.cache.get(key)
        if cached is not None:
            logger.debug("Cache hit: %s", key)
            return cached
        logger.debug("Cache miss: %s", key)
        result = TierResponse.model_validate(self._get_tier(tier_id))
        self.cache.set(key, result)
        return result

    def create(self, values: TierRequest) -> TierResponse:
        self._check_type_free(values.type)
        try:
            tier = self.tiers.add(
                tier_type=values.type,
                storage_limit_bytes=values.storage_limit_bytes,
                price_ron=values.price_ron,
                max_file_size_bytes=values.max_file_size_bytes,
                max_shared_buckets=values.max_shared_buckets,
                description=values.description,
            )
            self.session.commit()
        except IntegrityError as error:
            self._raise_type_taken(error)
        self._clear_cache()
        logger.info("Tier %s (%s) created", tier.id, tier.type)
        return TierResponse.model_validate(tier)

    def update(self, tier_id: uuid.UUID, values: TierRequest) -> TierResponse:
        """Change the type, the price and the limits. The new limits apply right away:
        buckets and uploads read them from the database, not from this cache."""
        tier = self._get_tier(tier_id)
        if tier.type == TierType.FREE and values.type != TierType.FREE:
            raise BusinessRuleError(FREE_TIER_FIXED)
        self._check_type_free(values.type, exclude_id=tier.id)
        try:
            self.tiers.update(
                tier,
                tier_type=values.type,
                storage_limit_bytes=values.storage_limit_bytes,
                price_ron=values.price_ron,
                max_file_size_bytes=values.max_file_size_bytes,
                max_shared_buckets=values.max_shared_buckets,
                description=values.description,
            )
            self.session.commit()
        except IntegrityError as error:
            self._raise_type_taken(error)
        self._clear_cache()
        logger.info("Tier %s (%s) updated", tier.id, tier.type)
        return TierResponse.model_validate(tier)

    def delete(self, tier_id: uuid.UUID) -> None:
        """Only an unused tier can be deleted, and never the free tier."""
        tier = self._get_tier(tier_id)
        if tier.type == TierType.FREE:
            raise BusinessRuleError(FREE_TIER_FIXED)
        references = self.tiers.count_references(tier.id)
        if references:
            raise ConflictError(
                f"The tier is still used by {references} users, subscriptions "
                "or payments."
            )
        self.tiers.delete(tier)
        self.session.commit()
        self._clear_cache()
        logger.info("Tier %s (%s) deleted", tier.id, tier.type)

    def _get_tier(self, tier_id: uuid.UUID) -> Tier:
        tier = self.tiers.get_by_id(tier_id)
        if tier is None:
            raise NotFoundError(TIER_NOT_FOUND)
        return tier

    def _check_type_free(
        self, tier_type: str, exclude_id: uuid.UUID | None = None
    ) -> None:
        existing = self.tiers.get_by_type(tier_type)
        if existing is not None and existing.id != exclude_id:
            raise ConflictError(TYPE_TAKEN)

    def _clear_cache(self) -> None:
        # After the commit, so a concurrent read cannot cache the old data again.
        self.cache.delete_prefix(CACHE_PREFIX)
        logger.debug("Tier cache cleared")

    def _raise_type_taken(self, error: IntegrityError) -> NoReturn:
        """Another request saved the same type in the meantime."""
        self.session.rollback()
        raise ConflictError(TYPE_TAKEN) from error
