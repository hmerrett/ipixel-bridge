"""Small asyncio helpers."""

from __future__ import annotations

import asyncio
from typing import Optional


async def wait_event(event: asyncio.Event, timeout: Optional[float]) -> bool:
    """Wait until ``event`` is set or ``timeout`` passes; True if it was set.

    asyncio.wait_for() on Python 3.10 and 3.11 can swallow a cancellation that arrives just as
    the event is set, which leaves tasks that refuse to stop. asyncio.wait() does not.
    """
    if event.is_set():
        return True
    waiter = asyncio.ensure_future(event.wait())
    try:
        done, _ = await asyncio.wait({waiter}, timeout=timeout)
        return bool(done)
    finally:
        if not waiter.done():
            waiter.cancel()
