"""Where ended sessions are remembered. Every worker of an app must see the same store."""

import time
from typing import Any, Protocol


class Store(Protocol):
    async def end(self, key: str, at: int, keep_seconds: int) -> None:
        """Remember that everything under key ended at this time. Never move the time back."""

    async def ended_at(self, key: str) -> int | None:
        """When key ended, or None."""


class MemoryStore:
    """For one process. With several workers or servers, use RedisStore."""

    def __init__(self) -> None:
        self._ended: dict[str, tuple[int, float]] = {}

    async def end(self, key: str, at: int, keep_seconds: int) -> None:
        now = time.monotonic()
        self._ended = {k: v for k, v in self._ended.items() if v[1] > now}
        at = max(at, self._ended.get(key, (at, 0))[0])
        self._ended[key] = (at, now + keep_seconds)

    async def ended_at(self, key: str) -> int | None:
        at, until = self._ended.get(key, (None, 0))
        return at if until > time.monotonic() else None


class RedisStore:
    """For several workers or servers. Takes a redis.asyncio client. Needs Redis 6.2 or newer."""

    def __init__(self, client: Any, prefix: str = "backchannel-logout:") -> None:
        self._client = client
        self._prefix = prefix

    async def end(self, key: str, at: int, keep_seconds: int) -> None:
        # ZADD GT only ever raises the time, in one step: two workers ending the same key at once cannot move it back.
        async with self._client.pipeline(transaction=True) as pipe:
            pipe.zadd(self._prefix + key, {"at": at}, gt=True)
            pipe.expire(self._prefix + key, keep_seconds)
            await pipe.execute()

    async def ended_at(self, key: str) -> int | None:
        value = await self._client.zscore(self._prefix + key, "at")
        return None if value is None else int(value)
