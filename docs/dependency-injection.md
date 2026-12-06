# Business layer and dependency injection

## Layers

```
routers (presentation)  →  services (business layer)  →  repositories (data access)  →  database
```

- **Routers** (`app/api/routers`) handle HTTP only: they read the request, call a service and
  return the response.
- **Services** (`app/services`) hold the business rules (unique names, tier limits, storage
  quota, permissions, soft delete) and decide when a transaction is committed.
- **Repositories** (`app/repositories`) only run queries and `flush()`.

## Dependency injection

Nothing builds its own dependencies. FastAPI's dependency injection (`Depends`) builds them, and
`app/api/container.py` is the one place that says how:        

The interfaces are `typing.Protocol` classes: any class with the same methods satisfies them, so
a test can pass a fake repository to a service without a database.

Example, from a request to the database:

```python
# app/api/container.py: registration
def get_user_repository(session: DbSession) -> UserRepositoryProtocol:
    return UserRepository(session)

def get_user_service(session: DbSession, users: UserRepositoryDep, ...) -> UserService:
    return UserService(session, users, ...)

UserServiceDep = Annotated[UserService, Depends(get_user_service)]

# app/api/routers/users.py: the router only declares what it needs
@router.get("")
def index(request: Request, users: UserServiceDep): ...
```

## Lifetimes: Singleton, Scoped, Transient

FastAPI does not have the three names, but each one is a setting of `Depends`.

| Lifetime      | How to switch                                                      | One instance per             |
| ------------- | ------------------------------------------------------------------ | ---------------------------- |
| **Scoped**    | `Depends(provider)` (the default: cached for the request)          | request                      |
| **Transient** | `Depends(provider, use_cache=False)`                               | injection                    |
| **Singleton** | decorate the provider with `@functools.lru_cache`, or build the object once at module level | application |

### Scoped (used by the project)

```python
DbSession = Annotated[Session, Depends(get_db)]
```

Within one request, every dependency is built once and shared, so the route, `UserService`,
`BucketService` and their repositories all use **the same session**. A service's `commit()`
therefore saves everything its repositories changed, as one transaction. The next request gets
new instances. `get_db` closes the session when the request ends.

### Transient

```python
DbSession = Annotated[Session, Depends(get_db, use_cache=False)]
```

Every injection gets a new instance, even within the same request. For the session this breaks
the unit of work: a service commits *its* session, while its repositories write in *other*
sessions, whose changes are never committed. Transient fits small objects without shared state.

### Singleton

```python
@lru_cache
def get_settings() -> Settings: ...
```

One instance for the whole application, shared by every request. Good for read-only objects
such as the settings (`get_settings` in `app/core/config.py` already works this way) or the
Jinja templates. Wrong for the session: it would be shared by concurrent requests (a `Session` is
not thread-safe), never closed, and one failed transaction would affect every later request.
