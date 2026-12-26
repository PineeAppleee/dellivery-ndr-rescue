from __future__ import annotations

import asyncio
import heapq
import time
from collections import deque
from collections.abc import Callable


class KeyedPriorityRateLimiter:
    """Single-process sliding-window rate limiter per TMS API key hash.

    Priority values: lower runs first (WRITE=0, CHAT=1, POLL=2).
    """

    def __init__(
        self,
        limit_per_minute: int = 28,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] | None = None,
    ) -> None:
        self.limit_per_minute = limit_per_minute
        self.window_seconds = window_seconds
        self._clock = clock
        self._sleep = sleep or asyncio.sleep
        self._calls: dict[str, deque[float]] = {}
        self._blocked_until: dict[str, float] = {}
        self._waiters: dict[str, list[tuple[int, int, asyncio.Future[None]]]] = {}
        self._seq = 0
        self._lock = asyncio.Lock()

    def penalize(self, key_hash: str, retry_after_seconds: float) -> None:
        deadline = self._clock() + max(0.0, retry_after_seconds)
        prev = self._blocked_until.get(key_hash, 0.0)
        if deadline > prev:
            self._blocked_until[key_hash] = deadline

    def _prune(self, key_hash: str, now: float) -> deque[float]:
        dq = self._calls.setdefault(key_hash, deque())
        cutoff = now - self.window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()
        return dq

    def _wait_seconds(self, key_hash: str, now: float) -> float:
        blocked = self._blocked_until.get(key_hash, 0.0)
        if blocked > now:
            return blocked - now
        dq = self._prune(key_hash, now)
        if len(dq) >= self.limit_per_minute:
            return max(0.0, (dq[0] + self.window_seconds) - now)
        return 0.0

    async def acquire(self, key_hash: str, priority: int = 1) -> None:
        async with self._lock:
            now = self._clock()
            waiters = self._waiters.setdefault(key_hash, [])
            while waiters and waiters[0][2].cancelled():
                heapq.heappop(waiters)
            if not waiters and self._wait_seconds(key_hash, now) <= 0.0:
                self._prune(key_hash, now).append(now)
                return
            self._seq += 1
            fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            entry = (priority, self._seq, fut)
            heapq.heappush(waiters, entry)

        try:
            while True:
                async with self._lock:
                    waiters = self._waiters[key_hash]
                    while waiters and waiters[0][2].cancelled():
                        heapq.heappop(waiters)
                    if waiters and waiters[0][2] is fut:
                        now = self._clock()
                        delay = self._wait_seconds(key_hash, now)
                        if delay <= 0.0:
                            heapq.heappop(waiters)
                            self._prune(key_hash, now).append(now)
                            return
                    else:
                        delay = 0.05
                await self._sleep(min(delay, 1.0) if delay > 0 else 0.01)  # type: ignore[misc]
        except BaseException:
            async with self._lock:
                cur_waiters = self._waiters.get(key_hash)
                if cur_waiters:
                    try:
                        cur_waiters.remove(entry)
                    except ValueError:
                        pass
                    else:
                        heapq.heapify(cur_waiters)
            raise
