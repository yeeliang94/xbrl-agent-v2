"""Asking whether an agent should stop, between its steps and while a model call is under way.

The answer is read from the database. A database that is busy for a moment says nothing about the person's
wish, so it counts as "not yet": the next look, half a second later, asks again. (Before 22 December 2026
one such error ended the whole agent run.)
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

STOP_POLL_SECONDS = 0.5


def steady(should_stop: Callable[[], Any]) -> Callable[[], Any]:
    """`should_stop`, answering False when the database cannot be read just now."""
    def ask() -> Any:
        try:
            return should_stop()
        except sqlite3.OperationalError:
            logger.warning("Could not read whether to stop; asking again shortly.", exc_info=True)
            return False
    return ask


async def asked(should_stop: Callable[[], Any]) -> Any:
    """True, or the plain sentence saying why, when the agent should stop. Off the event loop, so a slow
    database never holds up the other agents."""
    return await asyncio.to_thread(should_stop)


async def watch(should_stop: Callable[[], Any], poll: Optional[float] = None) -> Any:
    """Wait until `should_stop()` becomes truthy. Sleeps first so fast turns make zero extra calls."""
    interval = STOP_POLL_SECONDS if poll is None else poll
    while True:
        await asyncio.sleep(interval)
        answer = await asked(should_stop)
        if answer:
            return answer
