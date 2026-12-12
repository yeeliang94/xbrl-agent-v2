"""Model request resilience: retry scheduling, Retry-After handling, and gateway cache-key fallback.

Ported from Document Agent's proxy speed-ups (Dec 2026):
- One retry owner: SDK retries are disabled on the HTTP client so a busy gateway
  is never retried 4x4 times.
- Retries transient failures (timeouts, connection drops, HTTP 408/409/429/5xx)
  and honours numeric Retry-After headers (capped at 60 s).
- Resets the failure count automatically on every new model request (so earlier
  transient drops never count against later steps that made progress).
- Strips `openai_prompt_cache_key` for the rest of the run if a gateway refuses it.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from typing import Any, Callable, Optional

from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
)
from pydantic_ai.models.wrapper import WrapperModel

logger = logging.getLogger(__name__)

RETRY_WAITS: tuple[float, ...] = (2.0, 10.0, 30.0)
MAX_RETRY_AFTER = 60.0
_RETRYABLE_STATUSES = frozenset({408, 409, 429})
_CACHE_KEY_RE = re.compile(r"prompt_cache_key|cache_key|cache.?key", re.IGNORECASE)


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


def cache_key_refused(exc: BaseException, model_settings: Any) -> bool:
    """True when the gateway refused `openai_prompt_cache_key` on a 400/422."""
    if not isinstance(model_settings, dict) or not model_settings.get("openai_prompt_cache_key"):
        return False
    code = status_code_of(exc)
    if code not in (400, 422):
        return False
    return bool(_CACHE_KEY_RE.search(str(exc)))


def strip_cache_key(model_settings: Any) -> Any:
    """Return a shallow copy of `model_settings` without `openai_prompt_cache_key`."""
    if not isinstance(model_settings, dict) or "openai_prompt_cache_key" not in model_settings:
        return model_settings
    out = dict(model_settings)
    out.pop("openai_prompt_cache_key", None)
    return out


async def sleep_retry(seconds: float) -> None:
    """Isolated sleep helper so tests can patch it cleanly."""
    await asyncio.sleep(seconds)


class ResilientModel(WrapperModel):
    """Wraps a PydanticAI model to own transient retries (with Retry-After) and
    gateway `openai_prompt_cache_key` fallback.

    PydanticAI's `wrap_model_request` capability only allows calling its handler
    once per request, so retries live here on the model boundary instead.
    """

    def __init__(
        self,
        wrapped: Any,
        *,
        on_attempt: Optional[Callable[[int, Any, Optional[str]], None]] = None,
        cut_off_error: str = "Request cut off before the model replied.",
    ) -> None:
        super().__init__(wrapped)
        self._cache_key_dropped = False
        self._on_attempt = on_attempt
        self._cut_off_error = cut_off_error

    async def request(self, messages, model_settings, model_request_parameters):
        attempt = 0
        settings = model_settings
        while True:
            if self._cache_key_dropped:
                settings = strip_cache_key(settings)
            started = time.monotonic()
            try:
                response = await self.wrapped.request(messages, settings, model_request_parameters)
            except asyncio.CancelledError:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                if self._on_attempt is not None:
                    self._on_attempt(elapsed_ms, None, self._cut_off_error)  # no await: task is being cancelled
                raise
            except Exception as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                if self._on_attempt is not None:
                    await asyncio.to_thread(self._on_attempt, elapsed_ms, None, f"{type(exc).__name__}: {exc}")
                if not self._cache_key_dropped and cache_key_refused(exc, settings):
                    self._cache_key_dropped = True
                    settings = strip_cache_key(settings)
                    logger.warning("Gateway refused prompt_cache_key; retrying without it.")
                    continue
                if attempt < len(RETRY_WAITS) and is_retryable(exc):
                    delay = retry_delay(exc, attempt)
                    logger.warning("Transient model error (%s); retrying in %.1fs.", type(exc).__name__, delay)
                    attempt += 1
                    await sleep_retry(delay)
                    continue
                raise
            elapsed_ms = int((time.monotonic() - started) * 1000)
            if self._on_attempt is not None:
                await asyncio.to_thread(self._on_attempt, elapsed_ms, response, None)
            return response
