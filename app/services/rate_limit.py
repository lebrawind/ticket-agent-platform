from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

import redis as redis_lib

logger = logging.getLogger(__name__)


class RateLimiter:
    """Fixed-window rate limiter.

    Redis-backed when reachable (counter survives multi-worker deployments);
    degrades to an in-memory window when Redis is down, so rate limiting is a
    safety valve, never an availability risk.
    """

    def __init__(self, redis_url: str | None = None):
        self._redis = None
        if redis_url:
            try:
                client = redis_lib.from_url(redis_url, decode_responses=True)
                client.ping()
                self._redis = client
            except Exception as exc:
                logger.warning("[ratelimit] redis unavailable, using in-memory fallback: %s", exc)

    def allow(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        now = time.time()
        if self._redis is not None:
            try:
                window = int(now // window_seconds)
                rkey = f"ratelimit:{key}:{window}"
                count = self._redis.incr(rkey)
                if count == 1:
                    self._redis.expire(rkey, window_seconds + 1)
                return count <= limit
            except Exception as exc:
                logger.warning("[ratelimit] redis failed, falling back in-memory: %s", exc)
                self._redis = None
        return self._allow_memory(key, limit, window_seconds, now)

    def _allow_memory(self, key: str, limit: int, window_seconds: int, now: float) -> bool:
        window = self._memory[key]
        while window and now - window[0] > window_seconds:
            window.popleft()
        if len(window) >= limit:
            return False
        window.append(now)
        return True


# in-memory fallback store (per-process)
RateLimiter._memory = defaultdict(deque)