# CloudVault

CloudVault is a cloud file-storage web application. Users keep their files in **buckets**
(personal or shared with other users) and organise them in **folders**.

Main features:

- **Tiers** (`free`, `standard`, `premium`) with a storage quota, a maximum file size and a
  maximum number of shared buckets; paid tiers are bought through 30-day subscriptions, and
  every payment is kept as a transaction.
- **Personal and shared buckets**: every bucket counts toward its owner's quota, whoever uploads
  the files; the plan also limits how many shared buckets a user can own.
- **Folders and files**: folder trees inside a bucket. Files are uploaded by the browser straight
  to object storage (MinIO, S3-compatible) through presigned URLs and checked before they become
  available; the database keeps only the metadata.
- **Deduplication**: when a user turns it on, an upload with the same SHA-256 as one of their
  files is marked as a duplicate and reuses the stored object instead of a second copy.
- **Admin pages** for users, buckets and files, with soft delete for users.
- **In-memory cache** for the plans, and **logs** to a file, the console and Slack.

## Project structure

```
cloud_vault/
├── app/
│   ├── main.py           FastAPI app factory (create_app)
│   ├── core/             settings (pydantic-settings) and security helpers
│   ├── db/               engine, session factory, get_db dependency
│   ├── models/           SQLAlchemy models: one file per table, plus base.py
│   ├── repositories/     data access: database queries only
│   │   └── interfaces/   one interface (Protocol) per repository, plus UnitOfWork
│   ├── services/         business logic: rules, quotas, uploads; owns commit / rollback
│   │   ├── consumers/    consumers of the events: what happens after a change, one job each
│   │   └── results/      what the services return (dataclasses); the routers turn them into schemas
│   ├── storage/          object storage (MinIO) behind ObjectStorageProtocol
│   ├── events/           event bus: interfaces, the in-process publisher, the event classes
│   ├── messaging/        RabbitMQ: commands (queue) and broadcast events (fanout exchange)
│   ├── mail/             e-mail sending (SMTP) behind EmailSenderProtocol
│   ├── workers/          separate programs: email_worker.py sends the queued e-mails, storage_worker.py deletes the objects of deleted files; queue_worker.py holds QueueWorker, the abstract base of both
│   ├── schemas/          Pydantic request / response models
│   ├── api/
│   │   ├── container.py  dependency injection: builds the repositories and services
│   │   ├── deps.py       current user / admin, settings, templates
│   │   └── routers/      one router per resource, all collected into api_router
│   └── views/            Jinja2 templates
├── migrations/           Alembic environment and versions
├── docker/               MinIO set-up script (bucket, API user, lifecycle rule)
├── docs/                 dependency injection, deployment, events and queues, Postman collection
├── docker-compose.yml    MinIO, RabbitMQ, Mailpit
├── alembic.ini
├── requirements.txt
└── .env.example
```

How a request flows through the layers: **router → service → repository → model / database**.
Routers receive their services, and services their repositories, through dependency injection;
see [docs/dependency-injection.md](docs/dependency-injection.md), which also compares the Singleton,
Scoped and Transient lifetimes.

The services, in `app/services/`:

| Service | Responsibility |
|---------|----------------|
| `AuthService` | sign-in, tokens, sign-out; ends an expired plan at sign-in and token refresh |
| `UserService` | users and their settings (deduplication); deleting an account, the same from the admin pages and the API |
| `TierService` | plans (tiers), cached in memory |
| `SubscriptionService` | the current plan, buying or changing a plan, expired subscriptions |
| `TransactionService` | the payment history |
| `QuotaService` | the storage used and the limits (the plan plus the rewards bought with points): checks an upload, a new shared bucket and a plan change |
| `BucketService` | buckets and who can access them |
| `FolderService` | folder trees: create, rename, move, delete with their files |
| `UploadService` | uploads: the checks at start, the presigned form, the content checks and deduplication on confirm |
| `FileService` | confirmed files: list, download links, rename, move, delete |
| `PlanEmailService` | writes and sends the e-mails about plans; used by the worker |
| `PointsService` | points: awards the bonuses, the balance and history, redeems rewards |

`file_rules.py` holds the file name and folder checks shared by `UploadService` and
`FileService`; `file_objects.py` holds the object keys. `StoredObjectRemover` hands the objects of
deleted files to the storage worker, or deletes them itself while RabbitMQ is down (see
[Storage delete queue and worker](#storage-delete-queue-and-worker)).
`reward_rules.py` holds what each reward adds. The services return plain dataclasses from
`results/` (e.g. `TokenPair`, `CurrentPlan`), not the Pydantic schemas: the routers turn them into
responses, so the services do not depend on the API.
Services may use other services, also through the container: `UploadService` gets
`BucketService` (access to the bucket) and `QuotaService` (the storage limit).

## Getting started

### 1. Prerequisites

- Python 3.12 or newer
- PostgreSQL 15 or newer, running locally
- Docker (Docker Desktop or Rancher Desktop), for MinIO, RabbitMQ and Mailpit

### 2. Virtual environment and dependencies

Windows (cmd / PowerShell):

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configuration

Copy the example file, then set your PostgreSQL user and password in `DATABASE_URL`:

```bash
copy .env.example .env
```

On Linux / macOS use `cp .env.example .env` instead.

Set `JWT_SECRET_KEY` to a random value of at least 32 characters; the app does not start without it:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

`.env` is ignored by git, so never commit real credentials.

### 4. Database

Create an empty database. The default name is `cloud_vault`:

```bash
psql -U postgres -c "CREATE DATABASE cloud_vault"
```

Apply all migrations:

```bash
alembic upgrade head
```

### 5. Object storage (MinIO)

Files are stored in MinIO, which runs in Docker. Set the `MINIO_*` and `S3_*` values in `.env`
(see `.env.example`), then start it:

```bash
docker compose up -d
```

`minio-init` runs once and then stops. It creates the private bucket `S3_BUCKET`, a user for the
API (`S3_ACCESS_KEY`) that can only use that bucket, and a rule that deletes unconfirmed uploads
(`uploads/`) after a day.

| URL | Description |
|-----|-------------|
| http://localhost:9000 | S3 API, used by the API and by the browser through presigned URLs |
| http://localhost:9001 | MinIO console (sign in with `MINIO_ROOT_USER`) |

MinIO no longer publishes community images, so the compose file uses Chainguard's images, built
from source and pinned by digest (the comments in `docker-compose.yml` show how to update them).
The data is kept in the `minio-data` volume; `docker compose down -v` deletes it.

### 6. Message broker and e-mails (RabbitMQ, Mailpit)

`docker compose up -d` also starts RabbitMQ and Mailpit. Set `RABBITMQ_DEFAULT_USER`,
`RABBITMQ_DEFAULT_PASS` and `RABBITMQ_URL` in `.env`; the container creates that user on its first
start. Mailpit catches the e-mails the worker sends, so nothing leaves this machine.

| URL | Description |
|-----|-------------|
| amqp://localhost:5672 | RabbitMQ, used by the API and the worker |
| http://localhost:15672 | RabbitMQ management (sign in with `RABBITMQ_DEFAULT_USER`) |
| http://localhost:8025 | Mailpit: the e-mails sent by the worker |

The RabbitMQ data is kept in the `rabbitmq-data` volume.

### 7. Run the application

```bash
uvicorn app.main:app --reload
```

The e-mails and the removal of deleted files from MinIO are done by separate programs. Start each
in its own terminal:

```bash
python -m app.workers.email_worker
python -m app.workers.storage_worker
```

| URL | Description |
|-----|-------------|
| http://127.0.0.1:8000/health | health check (also tests the database connection) |
| http://127.0.0.1:8000/docs | interactive API documentation (Swagger UI) |
| http://127.0.0.1:8000/login | login for the admin pages |

To run it in production mode so other devices on the network can open it, see
[docs/deployment.md](docs/deployment.md).

To try the API from Postman, import
[docs/postman/CloudVault.postman_collection.json](docs/postman/CloudVault.postman_collection.json).

## Admin pages

The server-rendered pages under `/users`, `/buckets` and `/files` are for administrators only
(`users.is_admin = true`). Without a session they redirect to `/login`; logged-in users who are
not administrators get `403`.

- The migrations create a demo administrator: `admin@example.com`, password `CloudVault-demo-2026`
  (the same password as the other demo accounts). Change it outside development.
- The session is a JWT kept in an HttpOnly, SameSite=Strict cookie, valid for
  `ADMIN_SESSION_EXPIRE_MINUTES` (60 by default). It is marked Secure when `DEBUG=false`.
- Admin sessions and API access tokens are not interchangeable: the cookie does not work as a
  Bearer token and an API token does not open the admin pages.
- The **Log out** button in the navigation bar removes the cookie.
- **Passwords:** a new user's password must have 8 to 128 characters, as in the API. The edit form
  has an optional **New password** field: left empty, the password stays the same; filled in, it
  replaces the password and revokes the user's refresh tokens, so they are signed out everywhere
  once their access token (15 minutes) expires.

## Deleting users

An account is deleted the same way from the admin pages (`/users/{id}/delete`) and by the user
(`DELETE /api/users/me`):

- the buckets the user owns are deleted for good, the shared ones too, with their folders,
  files, members and invitations; the content of their files is then removed from MinIO by the
  storage worker, except the objects other files still use (duplicates);
- the user leaves the shared buckets of other users; the files they uploaded there stay, since
  they belong to those buckets;
- every refresh token is revoked; the user cannot sign in and their access tokens stop working;
- the user itself is soft-deleted (`users.deleted_at` is set): the row stays, because payments,
  subscriptions and points point to it, and every user query skips it;
- email and username are unique among active users only (partial unique indexes), so they can be
  used by a new account;
- an admin cannot delete their own account from the admin pages;
- the last active administrator cannot be deleted, from the admin pages or with
  `DELETE /api/users/me` (`400`), so somebody can always open the admin pages. The active
  administrators are locked while an administrator is deleted, so two of them deleting each other
  at the same time cannot both succeed.

## Authentication API

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| POST | `/api/auth/register` | `email`, `username`, `password` | `201` user, `409` if email or username is taken |
| POST | `/api/auth/login` | `email`, `password` | `200` `access_token`, `refresh_token`, `expires_in`; `401` on wrong credentials |
| POST | `/api/auth/refresh` | `refresh_token` | `200` new token pair (the old refresh token is revoked) |
| POST | `/api/auth/logout` | `refresh_token` | `204` |
| GET | `/api/auth/me` | header `Authorization: Bearer <access_token>` | `200` current user |

- The **access token** is a JWT valid for `ACCESS_TOKEN_EXPIRE_MINUTES` (15 by default).
- The **refresh token** is a random string valid for `REFRESH_TOKEN_EXPIRE_DAYS` (7 by default).
  Only its SHA-256 hash is stored. Every refresh replaces it; reusing an old one revokes all
  of the user's refresh tokens.
- In `/docs`, click **Authorize** and paste the access token to call protected endpoints.

## Buckets API

All endpoints need `Authorization: Bearer <access_token>`.

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/buckets` | - | `200` buckets the user owns or is a member of |
| GET | `/api/buckets/{id}` | - | `200` bucket, `404` if it does not exist or the user has no access |
| POST | `/api/buckets` | `name`, `description`, `is_shared` | `201` bucket, `409` duplicate name, `400` shared bucket limit of the tier |
| PUT | `/api/buckets/{id}` | `name`, `description` | `200` bucket, `403` if the user is not the owner |
| DELETE | `/api/buckets/{id}` | - | `204`, `403` if the user is not the owner; also deletes the bucket's folders and files |

## Folders API

All endpoints need `Authorization: Bearer <access_token>`. The owner and the members of a
bucket can see and create its folders; only the bucket owner or the folder creator can
change or delete a folder. `parent_id: null` means the bucket root.

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/buckets/{id}/folders` | - | `200` all folders of the bucket (flat list, build the tree with `parent_id`), `404` without access |
| POST | `/api/buckets/{id}/folders` | `name`, `parent_id` | `201` folder, `404` unknown parent, `409` name taken on that level |
| PUT | `/api/folders/{id}` | `name`, `parent_id` | `200` folder (renamed and/or moved), `400` move into its own subfolders, `403`, `404` folder deleted meanwhile, `409` name taken. The renames, moves and deletes of one bucket's folders run one at a time, so two moves cannot make a cycle or undo each other unnoticed |
| DELETE | `/api/folders/{id}` | - | `204`, `403`, `404` folder deleted meanwhile; also deletes the subfolders and the files in them. Waits for the other folder changes of the bucket, so a folder moved into the subtree meanwhile is checked too |

Folder names are unique on each level, cannot be `.` or `..` and cannot contain `/` or `\`.
A folder that holds files of other users can be deleted only by the bucket owner.

## Files API

All endpoints need `Authorization: Bearer <access_token>`. The owner and the members of a bucket
can list, upload and download its files; only the bucket owner or the uploader can rename, move or
delete a file. `folder_id: null` (or no `folder_id`) means the bucket root.

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/buckets/{id}/files?folder_id=` | - | `200` the ready files directly in that folder, by name; `404` without access or unknown folder |
| POST | `/api/buckets/{id}/files/uploads` | `filename`, `size_bytes`, `content_type`, `folder_id` | `201` `file` (pending) and `upload` (`url`, `fields`, `expires_at`); `400` blocked type, size or quota; `409` name taken; `503` storage unavailable |
| POST | `/api/files/{id}/confirm` | - | `200` the ready file; `400` not uploaded, expired or refused content; `409` name taken meanwhile; `503` storage unavailable |
| GET | `/api/files/{id}/download?inline=` | - | `200` `url`, `expires_at`, `inline`; `404` unknown or unconfirmed file |
| PUT | `/api/files/{id}` | `filename`, `folder_id` | `200` file (renamed and/or moved), `403`, `409` name taken in the target folder |
| DELETE | `/api/files/{id}` | - | `204`, `403`; also cancels an upload in progress |

An upload has three steps, so the file never passes through the API:

1. **Start:** `POST /api/buckets/{id}/files/uploads`. The API checks the name, the blocked types,
   the size and the quota, saves the file as `pending` and returns a presigned POST to
   `uploads/<file id>`, valid for `UPLOAD_URL_EXPIRES_SECONDS` (900 by default).
2. **Upload:** the client POSTs every field of `upload.fields`, then the file last as `file`, to
   `upload.url` (multipart/form-data). MinIO answers `204` and accepts only the announced size.
3. **Confirm:** `POST /api/files/{id}/confirm`. The API checks the size again, detects the real
   type from the content, computes the SHA-256, copies the object to `files/<file id>` (or reuses
   the object of an identical file, see [deduplication](#settings-api-and-deduplication)) and marks
   the file `ready`. Only now it is listed, can be downloaded and counts toward the quota.

Rules:

- **Names** follow the folder rules and are unique among the ready files of a folder. An upload in
  progress does not reserve its name, so it is checked again on confirm.
- **Blocked types:** executables and scripts (`.exe`, `.dll`, `.bat`, `.ps1`, `.jar`, ...), by
  extension at the start and by content on confirm. A refused upload is removed.
- **Size:** at most the plan's maximum file size and `MAX_UPLOAD_BYTES` (100 MB by default).
- **Quota:** every bucket of the owner counts, personal or shared. Uploads not confirmed yet keep
  their space for a day, and the uploads of one owner are checked one at a time (the owner's row
  is locked with `SELECT … FOR NO KEY UPDATE`), so parallel uploads cannot exceed the quota
  together. An upload refused on confirm (wrong size, executable, name taken meanwhile) is removed
  and frees its space at once.
- **Expiry:** an upload not confirmed within a day can no longer be confirmed, and the MinIO
  lifecycle rule deletes its object.
- **Download:** a presigned link valid for `DOWNLOAD_URL_EXPIRES_SECONDS` (300 by default) that
  downloads the file under its name. With `inline=true`, images, PDFs, video and audio open in the
  browser with the detected type; any other type is still downloaded (`inline: false`).
- **Storage:** the object key is built from the file id, so renaming or moving a file never
  touches MinIO. Deleting a file, a folder or a bucket removes the rows first; the objects that no
  other file uses are then deleted by the storage worker (see
  [Storage delete queue and worker](#storage-delete-queue-and-worker)).

## Tiers API

All endpoints need `Authorization: Bearer <access_token>`. Reading is open to every signed-in user;
creating, updating and deleting need an administrator (`403` otherwise). A tier is addressed by its
UUID; `type` (`free`, `standard`, ...) is its unique code.

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/tiers` | - | `200` all plans, cheapest first |
| GET | `/api/tiers/{id}` | - | `200` plan, `404` if it does not exist |
| POST | `/api/tiers` | `type`, `storage_limit_bytes`, `price_ron`, `max_file_size_bytes`, `max_shared_buckets`, `description` | `201` plan, `409` if the type is taken |
| PUT | `/api/tiers/{id}` | the same fields | `200` plan, `409` if the type is taken |
| DELETE | `/api/tiers/{id}` | - | `204`, `409` while users, subscriptions or payments use it |

The `free` tier is what new users get, so it can be edited but not renamed or deleted (`400`).
The plans are kept in a cache, and every change is written to the audit log; see [Cache](#cache)
and [Events](#events).

## Subscriptions and transactions API

All endpoints need `Authorization: Bearer <access_token>` and work on the signed-in user.

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/subscriptions/me` | - | `200` current plan (`tier`), active `subscription` (`null` on the free plan), `used_bytes`, `shared_buckets`, and the limits with the rewards bought with points: `storage_limit_bytes`, `shared_bucket_limit` (`null` = unlimited) |
| POST | `/api/subscriptions` | `tier_id` | `200` the new current plan; `400` the user does not fit the plan, `404` unknown plan, `409` already on this plan |
| GET | `/api/transactions` | - | `200` the user's payments, newest first: `amount`, `currency`, `tier`, `tier_id`, `status`, `created_at` |

Changing the plan (`SubscriptionService.change_plan`, with the limits checked by `QuotaService`):

- **Paid plan:** bought at once. A `confirmed` transaction is recorded at the plan price in RON
  (the payment is simulated; there is no payment provider yet) and a 30-day subscription starts.
- **Free plan:** ends the active subscription; no transaction is recorded.
- The previous subscription is closed (kept as history, `is_active = false`); its remaining days
  are not refunded. The same plan cannot be bought again while it is active (`409`): to extend it,
  the user buys it again after it ends.
- **Limits:** a plan is refused (`400`) when the user already uses more storage in their buckets
  (`used_bytes`) or owns more shared buckets than it allows. The message also says by how much the
  storage is over the limit, e.g. "You use 5 GB, which is 1 B more than the 5 GB of the 'free'
  plan."
- `users.tier_id` is a cache of the active subscription's tier. The partial unique index
  `uq_subscriptions_user_id_active` keeps at most one active subscription per user; a concurrent
  change gets `409`.

Expiry: subscriptions are not renewed automatically. At sign-in (`/api/auth/login`) and at every
token refresh (`/api/auth/refresh`), an expired subscription is deactivated and the user goes back
to the free plan, in the same transaction as the new tokens. Files above the free limits are kept,
but new uploads are refused by the quota check until space is freed or a plan is bought again.

On the admin pages, choosing a plan when creating or editing a user goes through the same steps
(`SubscriptionService.assign_plan`): a paid plan gets a 30-day subscription without a payment, the
free plan ends the active one, and the same limits apply, with the error shown in the form.

## Settings API and deduplication

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/users/me/settings` | - | `200` `dedup_enabled`, `updated_at` |
| PUT | `/api/users/me/settings` | `dedup_enabled` | `200` the new settings |
| DELETE | `/api/users/me` | - | `204` the account is deleted (see [Deleting users](#deleting-users)); `400` for the last active administrator |

Deduplication is off by default and applies per user, to the uploads confirmed after it is turned
on:

- On confirm (`POST /api/files/{id}/confirm`) the API already computes the SHA-256 of the upload.
  If the uploader has a ready file with the same hash and size, in any bucket, the new file gets
  `is_duplicate = true`, `original_file_id` and the original's `file_key`: nothing is copied to
  `files/`, and the upload object is removed.
- `file_key` is therefore not unique. Deleting a file, a folder or a bucket removes an object from
  MinIO only when no remaining file points to it, so deleting the original keeps the content of
  its duplicates.
- A duplicate is a normal file for the user: it can be renamed, moved, downloaded and deleted, and
  it counts toward the storage quota with its full size. Deduplication saves space in MinIO, not
  in the quota.
- `GET /api/buckets/{id}/files` and the other file responses include `is_duplicate`.

## Database migrations (Alembic)

1. Edit a model in `app/models/`. A new model must also be imported in `app/models/__init__.py`,
   otherwise Alembic will not see it.
2. Generate a migration:

   ```bash
   alembic revision --autogenerate -m "add avatar to buckets"
   ```

3. Review the generated file in `migrations/versions/`. Autogenerate does not detect everything:
   renames, for example, appear as a drop plus an add.
4. Apply it:

   ```bash
   alembic upgrade head
   ```

5. Run `alembic check`. It should report `No new upgrade operations detected.`

For data-only migrations (seed data), create an empty revision and write the inserts yourself:

```bash
alembic revision -m "seed demo buckets"
```

## Logs

The application uses the standard `logging` module, configured in `app/core/logging.py`.
Every module has its own logger (`logging.getLogger(__name__)`).

- **File:** all records go to `logs/app.log`, including the uvicorn server logs. The e-mail worker
  writes to `logs/worker.log` and the storage worker to `logs/storage-worker.log`.
  - At midnight the file is archived as `app.log.YYYY-MM-DD`.
  - Only the last `LOG_RETENTION_DAYS` archives are kept.
- **Console:** the same records, while the server runs.
- **Slack:** `ERROR` and `CRITICAL` records (unhandled errors, HTTP 500) are also posted to a Slack channel.
  - The message is short: level, logger, message and exception type. The traceback stays in the file.
  - The same error is posted at most once every `SLACK_ALERT_INTERVAL_SECONDS`.
  - Messages are sent from a background thread, so Slack never slows down a request.
  - If Slack is unreachable, only a warning is written to the file.

| Level | Used for |
|---|---|
| `DEBUG` | cache hits and misses, token refreshes (only with `LOG_LEVEL=DEBUG`) |
| `INFO` | sign-ins, created, updated and deleted users, buckets, files and tiers; plan changes and expired subscriptions; duplicate uploads and deduplication changes; refused requests (4xx) |
| `WARNING` | reuse of a revoked refresh token, non-admins trying the admin pages |
| `ERROR` | unhandled errors, with the traceback |

Passwords, tokens and e-mail addresses are never logged, only ids.

### Slack alerts

1. Create a Slack app at https://api.slack.com/apps (*From scratch*).
2. Enable **Incoming Webhooks** and add a webhook for the channel.
3. Put the URL in `.env` as `SLACK_WEBHOOK_URL`. Never commit it: anyone with the URL can post in the channel.
4. Send a test message:

   ```bash
   python -c "import logging; from app.core.config import get_settings; from app.core.logging import setup_logging; setup_logging(get_settings()); logging.getLogger('test').error('Slack test')"
   ```

## Cache

The plans (tiers) are read often and change rarely, so `TierService` keeps them in an in-memory
cache.

- **Where:** `app/core/cache.py`. `MemoryCache` is built on `cachetools.TTLCache`, behind a lock so
  parallel requests can use it. Services depend on `CacheProtocol` only, so another cache (e.g.
  Redis) could replace it without changing them.
- **Lifetime:** the cache is a singleton in the container (`get_cache` in `app/api/container.py`):
  one instance for the whole application, unlike the repositories and services, which are created
  for every request.
- **What is cached:** the list of plans (`tiers:all`) and each plan by id (`tiers:<id>`). The cache
  keeps immutable copies (`TierResponse`), never SQLAlchemy objects, which belong to one request's
  session.
- **Reads:** a cached copy is returned when there is one; otherwise the plans are loaded from the
  database and cached. Hits and misses are logged at `DEBUG`.
- **Invalidation:** every create, update or delete of a plan publishes an event. `TierCacheConsumer`
  removes all keys starting with `tiers:` right away in the instance that made the change, and the
  event reaches the other instances through RabbitMQ, where the same consumer clears theirs (see
  [Broadcast events](#broadcast-events)).
- **Settings:** entries expire after `CACHE_TTL_SECONDS` (300 by default); `CACHE_MAX_SIZE` limits
  the number of entries (1024 by default).
- **Limits:** the cache lives in the process memory. A restart empties it, and every instance has
  its own copy.

The bucket and upload limits of a user are read from the database, not from this cache, so a
changed limit applies immediately.

## Events

When a change is followed by several independent actions, the service publishes an event
(in-process publish/subscribe). The service does not know who reacts to it.

- **Where:** `app/events/` (`interfaces.py` with the protocols, `publisher.py` with the in-process
  `EventPublisher`). `EventPublisher.publish(event)` asks `ConsumerService` for the consumers of
  the event type and runs them one after the other, lowest `execution_priority` first.
- **In process:** the consumers are kept in a list and called directly, in the request that made
  the change. An event is therefore lost if the process stops while it is handled. What must reach
  other processes is sent on by a consumer, through RabbitMQ.
- **Events** are facts, named in the past tense, and are published after the change was
  committed. They carry only what the consumers need.
- **Consumers** (`app/services/consumers/`) have one job each. A consumer that fails is logged
  (`ERROR`, with the traceback) and the others still run; the change itself stays saved.
- **Registration:** `get_consumer_service` in `app/api/container.py` lists the consumers of each
  event. They are created for every request, so they share its database session.

| Event | Published by | Consumers, in order |
|-------|--------------|---------------------|
| `TierCreated`, `TierDeleted` | `TierService` (`POST`, `DELETE /api/tiers`) | 1. `TierEventForwarder`: sends the event to every instance<br>2. `TierAuditConsumer`: writes an `audit_logs` entry |
| `TierUpdated` | `TierService` (`PUT /api/tiers/{id}`) | 1. `TierEventForwarder`<br>2. `TierAuditConsumer`<br>3. `TierEmailConsumer`: queues an e-mail for each user of the plan |
| `FileUploaded` | `UploadService` (confirm of an upload) | `PointsConsumer`: B3, and B1 or B2 |
| `UserLoggedIn` | `AuthService` (sign-in and session refresh) | `PointsConsumer`: B4, B5 and the login streak |
| `DedupEnabled` | `UserService` (`PUT /api/users/me/settings`) | `PointsConsumer`: B6 |

`TierUpdated` is published only when a value changed. It carries the changed fields with their old
and new values (`changes`) and the admin who made the change (`changed_by`). The audit entry has
`action_type` `tier.created`, `tier.updated` or `tier.deleted`, `resource_type` `tier`, and the
type and the changes in `metadata`.

The reasons behind these choices, the delivery guarantees and RabbitMQ screenshots are in
[docs/events-and-queues.md](docs/events-and-queues.md).

## E-mail queue and worker

When the price or a limit of a plan changes, its users get an e-mail. Sending it must not delay the
admin's request, so `TierEmailConsumer` only puts one `SendPlanChangedEmail` command per user in a
RabbitMQ queue, and the worker (`app/workers/email_worker.py`) sends them.

- **Queue:** `emails.plan-changed`. It is durable and its messages are persistent, so they survive a
  broker restart and wait while no worker runs.
- **Sharing the work:** several workers can run at once. Each message goes to one of them, and a
  worker takes the next one only after it finished the current one (`prefetch_count=1`).
- **Delivery:** the worker acknowledges a message after the e-mail was sent. If it stops before
  that, another worker gets the message (at-least-once), so an e-mail may rarely be sent twice.
- **Failures:** sending is tried three times, 5 seconds apart. Then the message is moved to the
  dead-letter queue `emails.plan-changed.dead`.
- **RabbitMQ down:** the plan is still updated. The API logs an error and those e-mails are not
  sent. The worker keeps trying to reconnect.

## Storage delete queue and worker

Deleting a file, a folder, a bucket or an account removes the database rows at once. The content in
MinIO is removed afterwards by a separate program, so the request does not wait for MinIO.

- **Command:** after the commit, `StoredObjectRemover` keeps the keys that no other file uses
  (duplicates share their object) and queues them as `DeleteStoredObjects`, at most 1000 keys
  per message, as many as one S3 request deletes.
- **Queue:** `storage.delete-objects`, durable, with persistent messages. The worker
  (`app/workers/storage_worker.py`) deletes the keys and acknowledges the message afterwards.
- **Delivery:** at least once. Deleting an object twice does no harm, and a key nobody uses is
  never used again: new files get new keys, and a duplicate only reuses the key of a file that
  still exists.
- **Failures:** while MinIO is down, the delete is tried three times, 5 seconds apart. Then the
  message goes to the dead-letter queue `storage.delete-objects.dead`.
- **RabbitMQ down:** the objects are deleted directly in the request, as before the queue. If MinIO
  fails too, it is only logged and the objects stay behind.

## Queue workers

Both workers inherit from the abstract `QueueWorker` (`app/workers/queue_worker.py`), which holds
what every worker does the same way (template method):

- reads the messages of its queue one at a time and checks them against the command class;
- calls `handle(command)` and retries the errors listed in `retry_on` three times, 5 seconds
  apart;
- acknowledges the message after `handle` succeeded, or rejects it to the dead-letter queue;
- reconnects every 5 seconds while RabbitMQ is down, and stops on Ctrl+C.

A worker only sets what is its own:

| | `EmailWorker` | `StorageWorker` |
|---|---|---|
| **Queue** | `emails.plan-changed` | `storage.delete-objects` |
| **Command** | `SendPlanChangedEmail` | `DeleteStoredObjects` |
| **`handle`** | sends the e-mail | deletes the objects from MinIO |
| **Retried errors** | `OSError` (SMTP) | MinIO not reachable |
| **Log file** | `logs/worker.log` | `logs/storage-worker.log` |

The dependencies come through the constructor (`EmailWorker(emails)`, `StorageWorker(storage)`),
so tests can pass fakes; `create(settings)` builds the real ones when the worker starts.

## Broadcast events

Every instance of the API has its own cache, so all of them must know when a plan changes.
`TierEventForwarder` publishes the tier events to the RabbitMQ fanout exchange `events.tiers`, which
copies each message to every queue bound to it.

- **Subscribing:** each instance starts a `RabbitMQEventSubscriber` in the FastAPI `lifespan`. It
  listens in a background thread, through an exclusive queue named by the broker and deleted when
  the instance stops.
- **Handling:** `TierCacheConsumer` clears the cached plans of that instance. The instance that made
  the change has already cleared its own in the request, so the event only clears it again.
- **Delivery:** at most once, without acknowledgements. An instance that is not connected misses the
  event, so it clears its cached plans each time it (re)connects.
- **RabbitMQ down:** the API still starts and the plan is still saved. The instance that made the
  change shows it at once; the others may show old plans until the connection is back or their
  entries expire.

## Points

Users earn points for what they do in the application. The rules are rows of `bonus_rules`, seeded by
a migration together with the rewards in `redemption_rules`, so their points can be changed in the
database.

| Rule | Points | When |
|------|--------|------|
| B1 `upload_document` | 10 | a PDF, DOCX or XLSX file, once for each content, at most 5 uploads a day with B2 |
| B2 `upload_media` | 3 | a JPG, PNG or MP4 file, once for each content, at most 5 uploads a day with B1 |
| B3 `first_upload` | 50 | the first file ever |
| B4 `daily_login` | 5 | the first sign-in of a day |
| B5 `login_streak_7` | 25 | every 7 days in a row, on top of B4 |
| B6 `dedup_enabled` | 15 | deduplication turned on for the first time |

- **How:** the services publish events (see [Events](#events)), and `PointsConsumer` calls
  `PointsService`. If awarding fails, the upload, sign-in or setting is still saved and the error is
  logged.
- **File type:** detected from the content, so a PDF renamed to `.png` is still a document and a
  text file renamed to `.pdf` earns nothing. A content that already earned points earns nothing
  again: duplicates, and files deleted and uploaded again.
- **Days:** counted in Romanian time. A session refresh counts as a sign-in, so a user who stays
  signed in keeps the streak. A missed day starts the streak again from 1.
- **Balance:** `points_accounts.balance` changes in the same transaction as the `bonus_events` row.
  The account is locked meanwhile, so two requests cannot both award a bonus that is given once.

### Spending points

| Reward | Cost | What it gives |
|--------|------|---------------|
| `storage_5gb` | 100 | 5 GB more storage for 7 days |
| `storage_20gb` | 300 | 20 GB more storage for 30 days |
| `extra_shared_bucket` | 200 | one more shared bucket, for good |

- **Redeeming:** `PointsService.redeem()` checks the balance and records a `points_redemptions` row
  with `expires_at` (`NULL` = permanent). The points account is locked meanwhile, so two requests
  cannot spend the same points.
- **Applied by `QuotaService`:** the storage limit is the plan's storage plus the storage rewards
  that did not expire, and the shared bucket limit is the plan's limit plus the extra buckets.
  Rewards add up. An extra shared bucket cannot be redeemed on a plan with unlimited shared buckets.
- **When a reward expires:** files above the limit are kept, but new uploads are refused until space
  is freed, as with an expired subscription.
- **Not available yet:** the discounts, public sharing on Free and larger single files are listed
  with `available: false`; redeeming them returns `400`.

### Points API

All endpoints need `Authorization: Bearer <access_token>`.

| Method | Endpoint | Body | Response |
|--------|----------|------|----------|
| GET | `/api/points/me` | - | `200` `balance`, `current_streak`, `longest_streak`, `last_login_date` |
| GET | `/api/points/me/history` | - | `200` points earned and spent, newest first: `kind` (`earned` / `spent`), `rule_id`, `description`, `points` (negative when spent), `created_at`, `expires_at` |
| GET | `/api/points/rewards` | - | `200` the rewards, cheapest first, with `cost_points`, `duration_days` and `available` |
| POST | `/api/points/me/redemptions` | `reward_id` | `201` the redemption and the new `balance`; `400` not enough points, not available yet or unlimited shared buckets, `404` unknown reward |
