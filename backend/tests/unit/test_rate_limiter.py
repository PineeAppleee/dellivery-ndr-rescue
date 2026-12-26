from __future__ import annotations

import asyncio
import contextlib

from app.domain.types import RequestPriority
from app.integrations.rate_limiter import KeyedPriorityRateLimiter


async def test_priority_ordering_and_retry_after() -> None:
    now = [0.0]
    order: list[str] = []

    def clock() -> float:
        return now[0]

    async def fake_sleep(dt: float) -> None:
        now[0] += dt
        await asyncio.sleep(0)

    limiter = KeyedPriorityRateLimiter(limit_per_minute=1, clock=clock, sleep=fake_sleep)
    await limiter.acquire("k1", priority=RequestPriority.POLL)

    async def run(label: str, prio: int) -> None:
        await limiter.acquire("k1", priority=prio)
        order.append(label)

    # Enqueue POLL first, then CHAT, then WRITE while blocked
    t_poll = asyncio.create_task(run("poll", RequestPriority.POLL))
    await asyncio.sleep(0)
    t_chat = asyncio.create_task(run("chat", RequestPriority.CHAT))
    await asyncio.sleep(0)
    t_write = asyncio.create_task(run("write", RequestPriority.WRITE))
    await asyncio.sleep(0)

    await asyncio.gather(t_poll, t_chat, t_write)
    assert order == ["write", "chat", "poll"]


async def test_penalize_blocks_until_retry_after() -> None:
    now = [10.0]
    slept: list[float] = []

    async def fake_sleep(dt: float) -> None:
        slept.append(dt)
        now[0] += dt
        await asyncio.sleep(0)

    limiter = KeyedPriorityRateLimiter(limit_per_minute=28, clock=lambda: now[0], sleep=fake_sleep)
    limiter.penalize("k1", 3.0)
    await limiter.acquire("k1", priority=RequestPriority.WRITE)
    assert sum(slept) >= 3.0


async def test_cancelled_head_waiter_does_not_deadlock() -> None:
    now = [0.0]

    async def fake_sleep(dt: float) -> None:
        now[0] += dt
        await asyncio.sleep(0)

    limiter = KeyedPriorityRateLimiter(limit_per_minute=1, clock=lambda: now[0], sleep=fake_sleep)
    await limiter.acquire("k-cancel", priority=RequestPriority.WRITE)

    t1 = asyncio.create_task(limiter.acquire("k-cancel", priority=RequestPriority.WRITE))
    await asyncio.sleep(0)
    t1.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await t1

    await asyncio.wait_for(
        limiter.acquire("k-cancel", priority=RequestPriority.WRITE),
        timeout=1.0,
    )
