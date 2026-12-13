import asyncio
import time
from collections import defaultdict
from typing import Any, Optional


class CacheBackend:
    """Abstract distributed cache & atomic counter interface (Valkey/Redis or local dev fallback)."""

    async def get(self, key: str) -> Optional[str]:
        raise NotImplementedError

    async def set(self, key: str, value: str, ttl_seconds: int = 3600) -> None:
        raise NotImplementedError

    async def incr_with_ttl(self, key: str, ttl_seconds: int) -> int:
        raise NotImplementedError

    async def acquire_lock(self, key: str, ttl_seconds: int = 30) -> bool:
        raise NotImplementedError

    async def release_lock(self, key: str) -> None:
        raise NotImplementedError

    async def ping(self) -> bool:
        raise NotImplementedError


class InMemoryCacheBackend(CacheBackend):
    """Local development & test fallback for Valkey/Redis."""

    def __init__(self):
        self._store: dict[str, tuple[Any, float]] = {}
        self._locks: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def _purge_expired(self, now: float) -> None:
        expired = [k for k, (_, exp) in self._store.items() if exp and now > exp]
        for k in expired:
            del self._store[k]

    async def get(self, key: str) -> Optional[str]:
        async with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            item = self._store.get(key)
            if not item:
                return None
            val, exp = item
            if exp and now > exp:
                del self._store[key]
                return None
            return str(val)

    async def set(self, key: str, value: str, ttl_seconds: int = 3600) -> None:
        async with self._lock:
            exp = time.monotonic() + ttl_seconds if ttl_seconds > 0 else 0.0
            self._store[key] = (value, exp)

    async def incr_with_ttl(self, key: str, ttl_seconds: int) -> int:
        async with self._lock:
            now = time.monotonic()
            self._purge_expired(now)
            item = self._store.get(key)
            if item and (not item[1] or now <= item[1]):
                val = int(item[0]) + 1
                self._store[key] = (val, item[1])
                return val
            exp = now + ttl_seconds if ttl_seconds > 0 else 0.0
            self._store[key] = (1, exp)
            return 1

    async def acquire_lock(self, key: str, ttl_seconds: int = 30) -> bool:
        async with self._lock:
            now = time.monotonic()
            exp = self._locks.get(key)
            if exp and now <= exp:
                return False
            self._locks[key] = now + ttl_seconds
            return True

    async def release_lock(self, key: str) -> None:
        async with self._lock:
            self._locks.pop(key, None)

    async def ping(self) -> bool:
        return True


class ValkeyCacheBackend(CacheBackend):
    """Production distributed backend using Valkey / Redis async client with atomic Lua scripts."""

    _INCR_LUA = """
    local current = redis.call('INCR', KEYS[1])
    if tonumber(current) == 1 then
        redis.call('EXPIRE', KEYS[1], ARGV[1])
    end
    return current
    """

    def __init__(self, url: str):
        import redis.asyncio as aioredis
        self.url = url
        self._client = aioredis.from_url(url, decode_responses=True, socket_timeout=2.0)

    async def get(self, key: str) -> Optional[str]:
        return await self._client.get(key)

    async def set(self, key: str, value: str, ttl_seconds: int = 3600) -> None:
        if ttl_seconds > 0:
            await self._client.setex(key, ttl_seconds, value)
        else:
            await self._client.set(key, value)

    async def incr_with_ttl(self, key: str, ttl_seconds: int) -> int:
        res = await self._client.eval(self._INCR_LUA, 1, key, str(ttl_seconds))
        return int(res)

    async def acquire_lock(self, key: str, ttl_seconds: int = 30) -> bool:
        ok = await self._client.set(key, "1", ex=ttl_seconds, nx=True)
        return bool(ok)

    async def release_lock(self, key: str) -> None:
        await self._client.delete(key)

    async def ping(self) -> bool:
        try:
            return bool(await self._client.ping())
        except Exception:
            return False


_SHARED_CACHE: Optional[CacheBackend] = None


def get_cache_backend(valkey_url: Optional[str] = None, is_production: bool = False) -> CacheBackend:
    global _SHARED_CACHE
    if _SHARED_CACHE is not None:
        return _SHARED_CACHE
    if valkey_url:
        _SHARED_CACHE = ValkeyCacheBackend(valkey_url)
        return _SHARED_CACHE
    if is_production:
        raise RuntimeError("VALKEY_URL is required in production; refusing to silently disable distributed cache.")
    _SHARED_CACHE = InMemoryCacheBackend()
    return _SHARED_CACHE


def reset_cache_backend() -> None:
    global _SHARED_CACHE
    _SHARED_CACHE = None
