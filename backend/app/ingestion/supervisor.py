"""Restart long-running feed coroutines that die from an unexpected exception."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from time import monotonic

logger = logging.getLogger(__name__)
MAX_BACKOFF = 300.0
STABLE_AFTER = 60.0


async def supervise(
    name: str,
    factory: Callable[[], Awaitable[None]],
    *,
    max_backoff: float = MAX_BACKOFF,
    stable_after: float = STABLE_AFTER,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = monotonic,
) -> None:
    """Run ``factory()`` until it returns, restarting after any ``Exception``.

    A normal return means the feed is disabled or finished and is not restarted.
    Restarts back off exponentially (1s doubling to ``max_backoff``) and the delay resets
    once a run survives ``stable_after`` seconds. Cancellation always propagates.
    """
    backoff = 1.0
    while True:
        started = clock()
        try:
            await factory()
            return
        except Exception:
            if clock() - started >= stable_after:
                backoff = 1.0
            logger.exception("Feed %s crashed; restarting in %gs", name, backoff)
        await sleep(backoff)
        backoff = min(backoff * 2, max_backoff)
