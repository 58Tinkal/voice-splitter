"""Thread-safe in-memory sliding-window rate limiting.

Limits are per process: a multi-instance deployment would need a shared store
(Redis) for a global limit, but this protects a single Railway instance and all
its Groq/scrypt-backed endpoints.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    """Allow ``limit`` calls per identity inside ``window_seconds``."""

    limit: int
    window_seconds: float


_events: dict[str, deque[float]] = {}
_lock = threading.Lock()
_clock = time.monotonic


def reset() -> None:
    """Clear all recorded calls (used by tests)."""
    with _lock:
        _events.clear()


def retry_after(
    key: str, limit: Limit, *, now: float | None = None
) -> float | None:
    """Record a call and return seconds to wait, or ``None`` when allowed.

    Rejected calls are not recorded, so a client that keeps hammering does not
    extend its own penalty.
    """
    timestamp = _clock() if now is None else now
    with _lock:
        bucket = _events.setdefault(key, deque())
        cutoff = timestamp - limit.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit.limit:
            return max(bucket[0] + limit.window_seconds - timestamp, 0.0)
        bucket.append(timestamp)
        return None
