"""Shared HTTP helpers for the historical loaders: a thread-safe rate limiter and GET with retries."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable

import httpx

log = logging.getLogger(__name__)


class RateLimiter:
    """Minimum spacing between calls, shared across threads."""

    def __init__(self, min_interval_s: float):
        self.min_interval_s = min_interval_s
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            sleep = self._next - now
            self._next = max(now, self._next) + self.min_interval_s
        if sleep > 0:
            time.sleep(sleep)


def get_json(
    client: httpx.Client,
    url: str,
    params: dict,
    limiter: RateLimiter | None = None,
    headers: dict | None = None,
    max_tries: int = 8,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """GET with rate limiting and exponential backoff on 429, 5xx and transport errors."""
    delay = 2.0
    for attempt in range(1, max_tries + 1):
        if limiter:
            limiter.wait()
        try:
            r = client.get(url, params=params, headers=headers)
        except httpx.TransportError as e:
            if attempt == max_tries:
                raise
            log.warning("transport error %s, retry in %.0fs", type(e).__name__, delay)
            sleep(delay + random.random())
            delay = min(delay * 2, 60)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == max_tries:
                r.raise_for_status()
            ra = r.headers.get("retry-after")
            wait = float(ra) if ra and ra.replace(".", "", 1).isdigit() else delay
            log.warning("HTTP %s from %s, retry in %.0fs", r.status_code, url, wait)
            sleep(wait + random.random())
            delay = min(delay * 2, 60)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("unreachable")
