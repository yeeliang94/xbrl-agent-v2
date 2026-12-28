"""Model request resilience: retry scheduling, Retry-After handling, and gateway cache-key fallback.

Ported from Document Agent's proxy speed-ups (Dec 2026):
- One retry owner: SDK retries are disabled on the HTTP client so a busy gateway
  is never retried 4x4 times.
- Retries transient failures (timeouts, connection drops, HTTP 408/409/429/5xx)
  and honours numeric Retry-After headers (capped at 60 s).
- Resets the failure count automatically on every new model request (so earlier
  transient drops never count against later steps that made progress).
- Waits out an outage: when a service that has answered before is unreachable or
  busy, it is tried again for up to ten minutes, so an agent's work is not lost
  to a short outage. Any other failure gets three more tries. `on_wait` hears of
  each wait and may end it (a person pressed Stop).
- Limits how long one call may take (`call_limits`): a call that hangs is cut off
  and sent again with a longer limit, so a slow answer still arrives.
- Shares one limit on calls under way (`MAX_CALLS`) between every agent and page
  on this server, shared fairly between the filings, so they do not flood the service.
- Stops the agent's own clock while it waits (`budget.waiting`): only work uses it up.
- Drops the OpenAI cache settings (`openai_prompt_cache_key`, `openai_cache_instructions`)
  for the rest of the server's life if a gateway refuses either, and retries at once.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from collections import Counter
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Optional
from weakref import WeakKeyDictionary

from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
)
from pydantic_ai.models.wrapper import WrapperModel

from app.agents import budget

logger = logging.getLogger(__name__)

RETRY_WAITS: tuple[float, ...] = (2.0, 10.0, 30.0)
MAX_RETRY_AFTER = 60.0
OUTAGE_WAIT = 60.0        # between tries once RETRY_WAITS are used, during an outage
OUTAGE_PATIENCE = 600.0   # how long one call waits, in all, for a service that is down
# How long one call may take: the first try, then the second. The longest call in 45 benchmark filings took
# 86 seconds.
CALL_LIMITS: tuple[float, ...] = (240.0, 300.0)
_DEFAULT_MAX_CALLS = 16
MAX_CALLS = _DEFAULT_MAX_CALLS            # model calls under way at once, on the whole server
_RETRYABLE_STATUSES = frozenset({408, 409, 429})
_OUTAGE_STATUSES = frozenset({429, 502, 503, 504, 529})
# Models that have answered since the server started. One that never has may be set up wrongly, so a person
# hears of the failure at once instead of after a long wait.
_answered: set[str] = set()
_gates: WeakKeyDictionary = WeakKeyDictionary()   # event loop -> its `_Gate`
# Request settings a gateway may not know. When one refuses a group's field with a 400 or 422
# naming it, the call is sent again without that group's settings; once a call without them
# succeeds, every later agent skips them too, until the server restarts.
OPTIONAL_SETTINGS = {
    "the prompt cache settings": (("openai_prompt_cache_key", "openai_cache_instructions"),
                                  re.compile(r"prompt_cache_key|prompt_cache_breakpoint|cache_breakpoint", re.I)),
}
_refused: set[str] = set()


class CallTookTooLong(ModelRequestTimeout):
    """One model call passed its time limit on every try."""


class _Gate:
    """The shared limit on calls under way. When it is full, the next free place goes to the filing with the
    fewest calls under way, then to the call that has waited longest, so one filing never crowds out another."""

    def __init__(self, places: int) -> None:
        self.limit = places
        self.in_flight = 0
        self.busy: Counter = Counter()
        self.queue: list[tuple[Any, asyncio.Future]] = []

    @property
    def free(self) -> int:
        return max(0, self.limit - self.in_flight)

    def set_limit(self, places: int) -> None:
        self.limit = max(1, places)
        self._hand_out()

    def _hand_out(self) -> None:
        self.queue = [w for w in self.queue if not w[1].done()]
        while self.in_flight < self.limit and self.queue:
            filing, place = min(self.queue, key=lambda w: self.busy[w[0]])
            self.queue.remove((filing, place))
            self.in_flight += 1
            self.busy[filing] += 1
            place.set_result(None)

    def _give_back(self, filing: Any) -> None:
        self.in_flight = max(0, self.in_flight - 1)
        self.busy[filing] -= 1
        if not self.busy[filing]:
            del self.busy[filing]
        self._hand_out()

    @asynccontextmanager
    async def place(self, filing: Any) -> AsyncIterator[None]:
        place = asyncio.get_running_loop().create_future()
        self.queue.append((filing, place))
        self._hand_out()
        try:
            if not place.done():
                with budget.waiting():
                    await place
        except asyncio.CancelledError:
            if place.done() and not place.cancelled():   # it came through just as the wait was cut off
                self._give_back(filing)
            raise
        try:
            yield
        finally:
            self._give_back(filing)


def _current_max_calls() -> int:
    if MAX_CALLS != _DEFAULT_MAX_CALLS:
        return MAX_CALLS
    from app.settings import store as settings_store
    return settings_store.technical_limits()["max_concurrent_calls"]


def _gate() -> _Gate:
    here = asyncio.get_running_loop()
    cap = _current_max_calls()
    if here not in _gates:
        _gates[here] = _Gate(cap)
    else:
        _gates[here].set_limit(cap)
    return _gates[here]


def status_code_of(exc: BaseException) -> Optional[int]:
    """Extract an HTTP status code from a PydanticAI or SDK exception chain."""
    seen: set[int] = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        code = getattr(cur, "status_code", None)
        if isinstance(code, int):
            return code
        resp = getattr(cur, "response", None)
        code = getattr(resp, "status_code", None)
        if isinstance(code, int):
            return code
        cur = cur.__cause__ or cur.__context__
    return None


def retry_after_of(exc: BaseException) -> Optional[float]:
    """Numeric Retry-After header from an exception chain, clamped to [0, MAX_RETRY_AFTER]."""
    seen: set[int] = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        resp = getattr(cur, "response", None)
        headers = getattr(resp, "headers", None)
        if headers:
            raw = headers.get("retry-after") or headers.get("Retry-After")
            if raw is not None:
                try:
                    return min(MAX_RETRY_AFTER, max(0.0, float(raw)))
                except (TypeError, ValueError):
                    return None
        cur = cur.__cause__ or cur.__context__
    return None


def is_retryable(exc: BaseException) -> bool:
    """True when `exc` is a transient transport or gateway error worth retrying."""
    if isinstance(exc, ModelQuotaExceededError):
        return False
    if isinstance(exc, (ModelConnectionError, ModelRequestTimeout, ModelRateLimitError)):
        return True
    code = status_code_of(exc)
    if code is not None:
        return code in _RETRYABLE_STATUSES or code >= 500
    if isinstance(exc, (ModelAPIError, ModelHTTPError)):
        return False
    name = type(exc).__name__
    return "Timeout" in name or "Connect" in name


def is_outage(exc: BaseException) -> bool:
    """True when the service is unreachable or busy, which passes with time; a call it answers with some
    other error may well fail the same way again."""
    if isinstance(exc, (ModelQuotaExceededError, CallTookTooLong)):
        return False
    if isinstance(exc, (ModelConnectionError, ModelRateLimitError)):
        return True
    return status_code_of(exc) in _OUTAGE_STATUSES


def retry_delay(exc: BaseException, attempt: int, waits: tuple[float, ...] = RETRY_WAITS, *, jitter: bool = True) -> float:
    """Seconds to wait before retry `attempt` (0-based), preferring Retry-After.
    Adds +-20% jitter to fallback waits so concurrent readers/jobs do not retry in lockstep."""
    after = retry_after_of(exc)
    if after is not None:
        return after
    base = waits[min(attempt, len(waits) - 1)]
    if not jitter or base <= 0:
        return base
    return round(base * random.uniform(0.8, 1.2), 2)


def refused_group(exc: BaseException, model_settings: Any) -> Optional[str]:
    """The group of optional settings a gateway refused with a 400 or 422 naming one of its fields."""
    if not isinstance(model_settings, dict) or status_code_of(exc) not in (400, 422):
        return None
    for group, (keys, named) in OPTIONAL_SETTINGS.items():
        if any(model_settings.get(k) for k in keys) and named.search(str(exc)):
            return group
    return None


def without(model_settings: Any, groups: set[str]) -> Any:
    """A shallow copy of `model_settings` without the settings of `groups`."""
    keys = {k for g in groups for k in OPTIONAL_SETTINGS[g][0]}
    if not isinstance(model_settings, dict) or not keys & set(model_settings):
        return model_settings
    return {k: v for k, v in model_settings.items() if k not in keys}


def _remember_refusals(refused: dict[str, Optional[int]]) -> None:
    """Called once a call without the refused settings succeeded. The log names the status only:
    a gateway's error body can echo the request, and document text never goes in the log."""
    for group, status in refused.items():
        if group not in _refused:
            _refused.add(group)
            logger.warning("The gateway refused %s (HTTP %s) and accepted the call without them; sending "
                           "calls without them until the server restarts.", group, status)


async def sleep_retry(seconds: float) -> None:
    """Isolated sleep helper so tests can patch it cleanly."""
    await asyncio.sleep(seconds)


class ResilientModel(WrapperModel):
    """Wraps a PydanticAI model to own transient retries (with Retry-After) and the
    gateway fallback for refused optional settings.

    PydanticAI's `wrap_model_request` capability only allows calling its handler
    once per request, so retries live here on the model boundary instead.
    """

    def __init__(
        self,
        wrapped: Any,
        *,
        on_attempt: Optional[Callable[[int, Any, Optional[str]], None]] = None,
        cut_off_error: str = "Request cut off before the model replied.",
        call_limits: Optional[tuple[float, ...]] = None,
        on_wait: Optional[Callable[[float], Awaitable[bool]]] = None,
        filing: Callable[[], Any] = lambda: None,
    ) -> None:
        super().__init__(wrapped)
        self._call_limits = call_limits or CALL_LIMITS
        self._on_wait = on_wait   # told of each wait in seconds; False ends the tries
        self._on_attempt = on_attempt
        self._filing = filing     # the filing (run id) a call is for, asked at each call
        self._cut_off_error = cut_off_error

    async def request(self, messages, model_settings, model_request_parameters):
        attempt = timeouts = 0
        waited = 0.0
        name = str(getattr(self.wrapped, "model_name", ""))
        settings = model_settings
        refused: dict[str, Optional[int]] = {}
        while True:
            settings = without(settings, _refused | set(refused))
            started = time.monotonic()
            try:
                async with _gate().place(self._filing()):
                    started = time.monotonic()   # the wait for a turn is not the call's
                    response = await self._limited(messages, settings, model_request_parameters, name,
                                                   self._call_limits[min(timeouts, len(self._call_limits) - 1)])
            except asyncio.CancelledError:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                if self._on_attempt is not None:
                    self._on_attempt(elapsed_ms, None, self._cut_off_error)  # no await: task is being cancelled
                raise
            except Exception as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                if self._on_attempt is not None:
                    await asyncio.to_thread(self._on_attempt, elapsed_ms, None, f"{type(exc).__name__}: {exc}")
                group = refused_group(exc, settings)
                if group is not None and group not in refused:
                    refused[group] = status_code_of(exc)
                    continue
                delay = retry_delay(exc, attempt)
                if isinstance(exc, CallTookTooLong):
                    timeouts += 1
                    again = timeouts < len(self._call_limits)
                elif is_outage(exc) and name in _answered:
                    if attempt >= len(RETRY_WAITS):
                        delay = max(delay, OUTAGE_WAIT)
                    again = waited + delay <= OUTAGE_PATIENCE
                else:
                    again = attempt < len(RETRY_WAITS) and is_retryable(exc)
                if again and (self._on_wait is None or await self._on_wait(delay)):
                    logger.warning("Transient model error (%s); retrying in %.1fs.", type(exc).__name__, delay)
                    attempt += 1
                    waited += delay
                    with budget.waiting():
                        await sleep_retry(delay)
                    continue
                raise
            elapsed_ms = int((time.monotonic() - started) * 1000)
            _answered.add(name)
            if refused:
                _remember_refusals(refused)
            if self._on_attempt is not None:
                await asyncio.to_thread(self._on_attempt, elapsed_ms, response, None)
            return response

    async def _limited(self, messages, settings, parameters, name: str, limit: float) -> Any:
        timer = asyncio.timeout(limit)
        try:
            async with timer:
                return await self.wrapped.request(messages, settings, parameters)
        except TimeoutError as exc:
            if not timer.expired():
                raise
            raise CallTookTooLong(name, limit) from exc
