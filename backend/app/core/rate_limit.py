"""Small in-process sliding-window limits for authentication and AI endpoints.

The API is deployed as a single process. Limits are deliberately conservative and kept per
process; a shared store would be needed if the service is ever scaled horizontally.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int, window_seconds: int) -> int | None:
        """Record an attempt. Return retry-after seconds when the limit is exceeded."""
        now = self._clock()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return max(1, math.ceil(window_seconds - (now - bucket[0])))
            bucket.append(now)
            return None

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


login_ip_limiter = SlidingWindowLimiter()
login_account_limiter = SlidingWindowLimiter()
ai_limiter = SlidingWindowLimiter()
