"""Fixed-window rate limiter for sensitive operations (Redis, with in-memory fallback)."""
import time
from collections import defaultdict

from fastapi import HTTPException, Request

from app.core.config import get_settings

_memory: dict[str, list[float]] = defaultdict(list)
_redis = None


def _client():
    global _redis
    if _redis is None:
        url = get_settings().redis_url
        if not url:
            return None
        try:
            import redis

            _redis = redis.Redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5)
            _redis.ping()
        except Exception:
            _redis = False
    return _redis or None


def rate_limit(bucket: str, per_minute: int | None = None):
    def dependency(request: Request) -> None:
        limit = per_minute or get_settings().rate_limit_per_minute
        ident = request.client.host if request.client else "unknown"
        key = f"rl:{bucket}:{ident}:{int(time.time() // 60)}"
        r = _client()
        if r is not None:
            try:
                count = r.incr(key)
                if count == 1:
                    r.expire(key, 61)
                if count > limit:
                    raise HTTPException(429, "Too many requests, try again in a minute", headers={"Retry-After": "60"})
                return
            except HTTPException:
                raise
            except Exception:
                pass
        now = time.time()
        hits = [t for t in _memory[key] if now - t < 60]
        hits.append(now)
        _memory[key] = hits
        if len(hits) > limit:
            raise HTTPException(429, "Too many requests, try again in a minute", headers={"Retry-After": "60"})

    return dependency
