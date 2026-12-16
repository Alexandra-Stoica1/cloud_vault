import logging
import uuid
from decimal import Decimal
from typing import Any, NoReturn

from sqlalchemy.exc import IntegrityError

from app.core.cache import CacheProtocol
from app.events import (
    EventPublisherProtocol,
    TierCreated,
    TierDeleted,
    TierUpdated,
)
from app.events.tier_events import TierChanges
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

# The fields an update can change, compared to tell the consumers what changed.
TRACKED_FIELDS = (
    "type",
    "storage_limit_bytes",
    "price_ron",
    "max_file_size_bytes",
    "max_shared_buckets",
    "description",
)


def tier_key(tier_id: uuid.UUID) -> str:
    return f"{CACHE_PREFIX}{tier_id}"


def _plain(value: Any) -> str | int | None:
    """A value that can be written to JSON: the price (Decimal) becomes a string."""
    return str(value) if isinstance(value, Decimal) else value


class TierService:
    def __init__(
        self,
        session: UnitOfWork,
        tiers: TierRepositoryProtocol,
        cache: CacheProtocol,
        events: EventPublisherProtocol,
    ) -> None:
        self.session = session
        self.tiers = tiers
        self.cache = cache
        self.events = events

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

    def create(
        self, values: TierRequest, changed_by: uuid.UUID | None = None
    ) -> TierResponse:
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
        logger.info("Tier %s (%s) created", tier.id, tier.type)
        self.events.publish(TierCreated(tier.id, tier.type, changed_by))
        return TierResponse.model_validate(tier)

    def update(
        self,
        tier_id: uuid.UUID,
        values: TierRequest,
        changed_by: uuid.UUID | None = None,
    ) -> TierResponse:
        """Change the type, the price and the limits. The new limits apply right away:
        buckets and uploads read them from the database, not from this cache.
        TierUpdated is published only when a value really changed."""
        tier = self._get_tier(tier_id)
        if tier.type == TierType.FREE and values.type != TierType.FREE:
            raise BusinessRuleError(FREE_TIER_FIXED)
        self._check_type_free(values.type, exclude_id=tier.id)
        before = {name: getattr(tier, name) for name in TRACKED_FIELDS}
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
        logger.info("Tier %s (%s) updated", tier.id, tier.type)
        changes = self._changes(before, tier)
        if changes:
            self.events.publish(TierUpdated(tier.id, tier.type, changes, changed_by))
        return TierResponse.model_validate(tier)

    def delete(self, tier_id: uuid.UUID, changed_by: uuid.UUID | None = None) -> None:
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
        logger.info("Tier %s (%s) deleted", tier.id, tier.type)
        self.events.publish(TierDeleted(tier.id, tier.type, changed_by))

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

    @staticmethod
    def _changes(before: dict[str, Any], tier: Tier) -> TierChanges:
        """The fields whose value changed, old and new. Values are compared as they are
        (15 == 15.00 for the price) and stored as plain values (the price as a string)."""
        return {
            name: {"old": _plain(before[name]), "new": _plain(getattr(tier, name))}
            for name in TRACKED_FIELDS
            if before[name] != getattr(tier, name)
        }

    def _raise_type_taken(self, error: IntegrityError) -> NoReturn:
        """Another request saved the same type in the meantime."""
        self.session.rollback()
        raise ConflictError(TYPE_TAKEN) from error
