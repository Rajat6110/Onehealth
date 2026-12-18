"""Background jobs: RQ when a worker is enabled, inline otherwise (tests, simple local runs)."""
import logging
from collections.abc import Callable

from app.core.config import get_settings

log = logging.getLogger("sentinel.tasks")
QUEUE_NAME = "sentinel"


def enqueue(func: Callable, *args, job_timeout: int = 1800, **kwargs) -> dict:
    s = get_settings()
    if s.worker_enabled and s.redis_url:
        try:
            from redis import Redis
            from rq import Queue

            job = Queue(QUEUE_NAME, connection=Redis.from_url(s.redis_url)).enqueue(func, *args, job_timeout=job_timeout, **kwargs)
            return {"mode": "queued", "job_id": job.id}
        except Exception:
            log.exception("queue unavailable, running inline")
    result = func(*args, **kwargs)
    return {"mode": "inline", "result": result}
