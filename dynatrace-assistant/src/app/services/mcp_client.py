"""Shared rate limiting for outbound Dynatrace MCP calls.

The Dynatrace MCP server enforces a fixed call budget per window. This limiter keeps the
combined rate of the agent and the sync jobs under that budget so calls are throttled locally
rather than rejected by the server.
"""

import asyncio
import time
from collections import deque


class RateLimiter:
    """Async sliding-window limiter capping calls to max_calls per window_seconds."""

    def __init__(self, max_calls: int, window_seconds: float) -> None:
        self._max_calls = max_calls
        self._window_seconds = window_seconds
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Block until a call slot is free within the current window, then record the call.

        The lock serializes concurrent callers so the window bookkeeping stays consistent, and
        sleeping is computed from the oldest in-window timestamp to avoid busy waiting.
        """
        while True:
            async with self._lock:
                now = time.monotonic()
                self._evict(now)
                if len(self._calls) < self._max_calls:
                    self._calls.append(now)
                    return
                wait_for = self._window_seconds - (now - self._calls[0])

            if wait_for > 0:
                await asyncio.sleep(wait_for)

    def _evict(self, now: float) -> None:
        """Drop timestamps that have aged out of the current window."""
        threshold = now - self._window_seconds
        while self._calls and self._calls[0] <= threshold:
            self._calls.popleft()
