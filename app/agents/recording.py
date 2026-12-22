"""What an agent run records as it goes: its progress rows and its model calls."""
from __future__ import annotations

import asyncio
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterator, Optional

from app.models import usage as model_usage
from app.runs.events import add_event

logger = logging.getLogger(__name__)


class Recorder:
    def __init__(self, spec: Any, run_id: Optional[int], job_id: Optional[int],
                 readable: Optional[Callable[[str], str]] = None):
        self.spec, self.run_id, self.job_id = spec, run_id, job_id
        self.readable = readable   # turns ids in an agent's own words into names a person knows

    async def event(self, kind: str, message: str, data: Optional[dict] = None, pages: Any = None) -> None:
        """A progress row. Same rule as `FiguresDeps.event`: a person reads the message, so field ids become
        names (`Outline.readable`), and the agent's own wording is kept in `data["raw"]` when it changed."""
        if self.spec.quiet:
            return
        try:
            if self.spec.agent:
                data = {**(data or {}), "agent": self.spec.agent}
            if self.readable is not None:
                shown = self.readable(message)
                if shown != message:
                    data = {**(data or {}), "raw": message}
                message = shown
            await asyncio.to_thread(
                add_event, self.spec.name, kind, message,
                run_id=self.run_id, job_id=self.job_id, data=data, pages=pages)
        except Exception:  # noqa: BLE001 - progress rows must never end a run
            logger.warning("Could not record an agent event", exc_info=True)


# Model calls -----------------------------------------------------------------

CUT_OFF = "Cut off before the model answered."


@dataclass
class CallLog:
    """Where the model calls of one agent run (or one transcribed page) are
    recorded: a `model_calls` row each, and the list for the caller's records."""
    run_id: Optional[int]
    source: str
    model_id: str
    page: Optional[int] = None
    agent: Optional[str] = None                 # the agent run as a person names it, for the run's cost
    calls: list = field(default_factory=list)   # (duration_ms, ModelResponse or None, error or None)
    cost_usd: Optional[float] = None
    # Told before each wait for a model service that did not answer; False ends the tries.
    on_wait: Optional[Callable[[float], Awaitable[bool]]] = None

    def record(self, duration_ms: int, response: Any, error: Optional[str]) -> None:
        self.calls.append((duration_ms, response, error))
        cost = model_usage.record_call(self.run_id, self.source, self.model_id,
                                       response.usage if response is not None else None,
                                       page=self.page, duration_ms=duration_ms, error=error, agent=self.agent)
        if cost is not None:
            self.cost_usd = (self.cost_usd or 0.0) + cost


CALL_LOG: ContextVar[Optional[CallLog]] = ContextVar("agent_call_log", default=None)


def current_call_log() -> Optional[CallLog]:
    """The `CallLog` of the agent run this code is inside, if any."""
    return CALL_LOG.get()


@contextmanager
def recording(log: CallLog) -> Iterator[CallLog]:
    """Model calls made in this block (and the tasks it starts) go to `log`."""
    token = CALL_LOG.set(log)
    try:
        yield log
    finally:
        CALL_LOG.reset(token)
