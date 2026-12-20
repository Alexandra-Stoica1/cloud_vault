from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.cache import CacheProtocol, MemoryCache
from app.core.config import get_settings
from app.db.session import get_db
from app.events import (
    ConsumerService,
    ConsumerServiceProtocol,
    DedupEnabled,
    EventPublisher,
    EventPublisherProtocol,
    FileUploaded,
    TierCreated,
    TierDeleted,
    TierUpdated,
    UserLoggedIn,
)
from app.messaging import (
    TIER_EVENTS_EXCHANGE,
    CommandSenderProtocol,
    EventBroadcasterProtocol,
    RabbitMQCommandSender,
    RabbitMQEventBroadcaster,
    RabbitMQEventSubscriber,
)
from app.repositories import (
    AuditLogRepository,
    BucketRepository,
    FileRepository,
    FolderRepository,
    PointsRepository,
    RefreshTokenRepository,
    SubscriptionRepository,
    TierRepository,
    TransactionRepository,
    UserRepository,
)
from app.repositories.interfaces import (
    AuditLogRepositoryProtocol,
    BucketRepositoryProtocol,
    FileRepositoryProtocol,
    FolderRepositoryProtocol,
    PointsRepositoryProtocol,
    RefreshTokenRepositoryProtocol,
    SubscriptionRepositoryProtocol,
    TierRepositoryProtocol,
    TransactionRepositoryProtocol,
    UserRepositoryProtocol,
)
from app.services import (
    AuthService,
    BucketService,
    FileService,
    FolderService,
    PointsService,
    QuotaService,
    StoredObjectRemover,
    SubscriptionService,
    TierService,
    TransactionService,
    UploadService,
    UserService,
)
from app.services.consumers import (
    PointsConsumer,
    TierAuditConsumer,
    TierCacheConsumer,
    TierEmailConsumer,
    TierEventForwarder,
)
from app.storage import ObjectStorageProtocol, S3ObjectStorage

# Unit of work of the request (one SQLAlchemy session, closed when the request ends).
DbSession = Annotated[Session, Depends(get_db)]


# Cache: singleton, one instance for the whole application
@lru_cache
def get_cache() -> CacheProtocol:
    settings = get_settings()
    return MemoryCache(
        maxsize=settings.cache_max_size, ttl_seconds=settings.cache_ttl_seconds
    )


CacheDep = Annotated[CacheProtocol, Depends(get_cache)]


# Object storage: singleton, the boto3 clients are thread-safe and reuse their connections
@lru_cache
def get_object_storage() -> ObjectStorageProtocol:
    return S3ObjectStorage(get_settings())


ObjectStorageDep = Annotated[ObjectStorageProtocol, Depends(get_object_storage)]


# Message broker: singleton, it keeps only the settings and connects when it sends
@lru_cache
def get_command_sender() -> CommandSenderProtocol:
    return RabbitMQCommandSender(get_settings())


CommandSenderDep = Annotated[CommandSenderProtocol, Depends(get_command_sender)]


@lru_cache
def get_event_broadcaster() -> EventBroadcasterProtocol:
    return RabbitMQEventBroadcaster(get_settings())


EventBroadcasterDep = Annotated[
    EventBroadcasterProtocol, Depends(get_event_broadcaster)
]


def create_tier_event_subscriber() -> RabbitMQEventSubscriber:
    """Started with the application (app/main.py): clears this instance's cached plans
    when a plan changes through any instance."""
    cache_consumer = TierCacheConsumer(get_cache())
    return RabbitMQEventSubscriber(
        get_settings(),
        TIER_EVENTS_EXCHANGE,
        on_event=cache_consumer.handle,
        # A change may have been missed while this instance was not connected.
        on_subscribed=cache_consumer.clear,
    )


# Repositories (data access layer): interface -> implementation


def get_user_repository(session: DbSession) -> UserRepositoryProtocol:
    return UserRepository(session)


def get_tier_repository(session: DbSession) -> TierRepositoryProtocol:
    return TierRepository(session)


def get_refresh_token_repository(session: DbSession) -> RefreshTokenRepositoryProtocol:
    return RefreshTokenRepository(session)


def get_bucket_repository(session: DbSession) -> BucketRepositoryProtocol:
    return BucketRepository(session)


def get_file_repository(session: DbSession) -> FileRepositoryProtocol:
    return FileRepository(session)


def get_folder_repository(session: DbSession) -> FolderRepositoryProtocol:
    return FolderRepository(session)


def get_subscription_repository(session: DbSession) -> SubscriptionRepositoryProtocol:
    return SubscriptionRepository(session)


def get_transaction_repository(session: DbSession) -> TransactionRepositoryProtocol:
    return TransactionRepository(session)


def get_audit_log_repository(session: DbSession) -> AuditLogRepositoryProtocol:
    return AuditLogRepository(session)


def get_points_repository(session: DbSession) -> PointsRepositoryProtocol:
    return PointsRepository(session)


UserRepositoryDep = Annotated[UserRepositoryProtocol, Depends(get_user_repository)]
TierRepositoryDep = Annotated[TierRepositoryProtocol, Depends(get_tier_repository)]
RefreshTokenRepositoryDep = Annotated[
    RefreshTokenRepositoryProtocol, Depends(get_refresh_token_repository)
]
BucketRepositoryDep = Annotated[
    BucketRepositoryProtocol, Depends(get_bucket_repository)
]
FileRepositoryDep = Annotated[FileRepositoryProtocol, Depends(get_file_repository)]
FolderRepositoryDep = Annotated[
    FolderRepositoryProtocol, Depends(get_folder_repository)
]
SubscriptionRepositoryDep = Annotated[
    SubscriptionRepositoryProtocol, Depends(get_subscription_repository)
]
TransactionRepositoryDep = Annotated[
    TransactionRepositoryProtocol, Depends(get_transaction_repository)
]
AuditLogRepositoryDep = Annotated[
    AuditLogRepositoryProtocol, Depends(get_audit_log_repository)
]
PointsRepositoryDep = Annotated[
    PointsRepositoryProtocol, Depends(get_points_repository)
]


# Events: which consumers handle each event. Created for every request, like the
# services, so the consumers share the request's session. TierCacheConsumer is here for
# this instance, and also gets the events through RabbitMQ (create_tier_event_subscriber)
# for the changes made through the other instances.


def get_points_service(
    session: DbSession, points: PointsRepositoryDep
) -> PointsService:
    return PointsService(session, points)


PointsServiceDep = Annotated[PointsService, Depends(get_points_service)]


def get_consumer_service(
    session: DbSession,
    cache: CacheDep,
    broadcaster: EventBroadcasterDep,
    audit_logs: AuditLogRepositoryDep,
    users: UserRepositoryDep,
    commands: CommandSenderDep,
    points: PointsServiceDep,
) -> ConsumerServiceProtocol:
    tier_consumers = [
        # Right away, without waiting for RabbitMQ, which may be down.
        TierCacheConsumer(cache),
        TierEventForwarder(broadcaster),
        TierAuditConsumer(session, audit_logs),
    ]
    points_consumers = [PointsConsumer(points)]
    return ConsumerService(
        {
            TierCreated: tier_consumers,
            TierUpdated: [*tier_consumers, TierEmailConsumer(users, commands)],
            TierDeleted: tier_consumers,
            FileUploaded: points_consumers,
            UserLoggedIn: points_consumers,
            DedupEnabled: points_consumers,
        }
    )


ConsumerServiceDep = Annotated[ConsumerServiceProtocol, Depends(get_consumer_service)]


def get_event_publisher(consumers: ConsumerServiceDep) -> EventPublisherProtocol:
    return EventPublisher(consumers)


EventPublisherDep = Annotated[EventPublisherProtocol, Depends(get_event_publisher)]

# Services (business layer)


def get_quota_service(
    buckets: BucketRepositoryDep,
    files: FileRepositoryDep,
    points: PointsRepositoryDep,
    users: UserRepositoryDep,
) -> QuotaService:
    return QuotaService(buckets, files, points, users)


QuotaServiceDep = Annotated[QuotaService, Depends(get_quota_service)]


def get_stored_object_remover(
    files: FileRepositoryDep,
    storage: ObjectStorageDep,
    commands: CommandSenderDep,
) -> StoredObjectRemover:
    return StoredObjectRemover(files, storage, commands)


StoredObjectRemoverDep = Annotated[
    StoredObjectRemover, Depends(get_stored_object_remover)
]


def get_subscription_service(
    session: DbSession,
    subscriptions: SubscriptionRepositoryDep,
    transactions: TransactionRepositoryDep,
    tiers: TierRepositoryDep,
    users: UserRepositoryDep,
    quota: QuotaServiceDep,
) -> SubscriptionService:
    return SubscriptionService(
        session, subscriptions, transactions, tiers, users, quota
    )


SubscriptionServiceDep = Annotated[
    SubscriptionService, Depends(get_subscription_service)
]


def get_user_service(
    session: DbSession,
    users: UserRepositoryDep,
    tiers: TierRepositoryDep,
    refresh_tokens: RefreshTokenRepositoryDep,
    buckets: BucketRepositoryDep,
    files: FileRepositoryDep,
    objects: StoredObjectRemoverDep,
    subscription_service: SubscriptionServiceDep,
    events: EventPublisherDep,
) -> UserService:
    return UserService(
        session,
        users,
        tiers,
        refresh_tokens,
        buckets,
        files,
        objects,
        subscription_service,
        events,
    )


UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_auth_service(
    session: DbSession,
    users: UserRepositoryDep,
    refresh_tokens: RefreshTokenRepositoryDep,
    user_service: UserServiceDep,
    subscription_service: SubscriptionServiceDep,
    events: EventPublisherDep,
) -> AuthService:
    return AuthService(
        session, users, refresh_tokens, user_service, subscription_service, events
    )


def get_bucket_service(
    session: DbSession,
    buckets: BucketRepositoryDep,
    users: UserRepositoryDep,
    files: FileRepositoryDep,
    quota: QuotaServiceDep,
    objects: StoredObjectRemoverDep,
) -> BucketService:
    return BucketService(session, buckets, users, files, quota, objects)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
BucketServiceDep = Annotated[BucketService, Depends(get_bucket_service)]


def get_file_service(
    session: DbSession,
    files: FileRepositoryDep,
    buckets: BucketRepositoryDep,
    folders: FolderRepositoryDep,
    bucket_service: BucketServiceDep,
    storage: ObjectStorageDep,
    objects: StoredObjectRemoverDep,
) -> FileService:
    return FileService(
        session, files, buckets, folders, bucket_service, storage, objects
    )


FileServiceDep = Annotated[FileService, Depends(get_file_service)]


def get_upload_service(
    session: DbSession,
    files: FileRepositoryDep,
    buckets: BucketRepositoryDep,
    folders: FolderRepositoryDep,
    users: UserRepositoryDep,
    bucket_service: BucketServiceDep,
    quota: QuotaServiceDep,
    storage: ObjectStorageDep,
    events: EventPublisherDep,
) -> UploadService:
    return UploadService(
        session,
        files,
        buckets,
        folders,
        users,
        bucket_service,
        quota,
        storage,
        events,
        max_upload_bytes=get_settings().max_upload_bytes,
    )


UploadServiceDep = Annotated[UploadService, Depends(get_upload_service)]


def get_tier_service(
    session: DbSession,
    tiers: TierRepositoryDep,
    cache: CacheDep,
    events: EventPublisherDep,
) -> TierService:
    return TierService(session, tiers, cache, events)


TierServiceDep = Annotated[TierService, Depends(get_tier_service)]


def get_folder_service(
    session: DbSession,
    folders: FolderRepositoryDep,
    files: FileRepositoryDep,
    buckets: BucketRepositoryDep,
    bucket_service: BucketServiceDep,
    objects: StoredObjectRemoverDep,
) -> FolderService:
    return FolderService(session, folders, files, buckets, bucket_service, objects)


FolderServiceDep = Annotated[FolderService, Depends(get_folder_service)]


def get_transaction_service(
    transactions: TransactionRepositoryDep,
) -> TransactionService:
    return TransactionService(transactions)


TransactionServiceDep = Annotated[TransactionService, Depends(get_transaction_service)]
