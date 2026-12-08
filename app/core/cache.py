import threading
from typing import Any, Protocol, runtime_checkable

from cachetools import TTLCache


@runtime_checkable
class CacheProtocol(Protocol):
    def get(self, key: str) -> Any | None:
        """The cached value, or None when the key is missing or expired."""
        ...

    def set(self, key: str, value: Any) -> None: ...

    def delete(self, key: str) -> None: ...

    def delete_prefix(self, prefix: str) -> None:
        """Remove every key that starts with the prefix, e.g. "tiers:"."""
        ...

    def clear(self) -> None: ...


class MemoryCache:
    def __init__(self, maxsize: int, ttl_seconds: int) -> None:
        self._entries: TTLCache[str, Any] = TTLCache(maxsize=maxsize, ttl=ttl_seconds)
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            return self._entries.get(key)

    def set(self, key: str, value: Any) -> None:
        if value is None:  # None means "not cached" in get()
            return
        with self._lock:
            self._entries[key] = value

    def delete(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def delete_prefix(self, prefix: str) -> None:
        with self._lock:
            for key in [key for key in self._entries if key.startswith(prefix)]:
                self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
