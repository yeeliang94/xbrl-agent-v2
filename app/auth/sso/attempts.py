"""Log ins under way at the firm's service. Each is kept here for ten minutes and used once.

In memory, which holds because the app runs as one process; a restart only means starting the log in again.
The browser holds a random key in a cookie and nothing else, so an answer from the service is taken only in
the browser that asked, and what is secret about the attempt never leaves the server.
"""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from app.auth.lockout import site
from app.auth.sso.settings import Service

KEEP_SECONDS = 600
# Anyone can begin a log in, so both what one address holds and the whole list have a limit. The oldest go first.
MAX_EACH = 200
MAX_ATTEMPTS = 10_000


@dataclass(frozen=True)
class Attempt:
    service: Service
    address: str                          # who began it
    # Set when an admin is testing settings: who they are and the session they did it from.
    testing_email: Optional[str] = None
    testing_session: Optional[str] = None
    # Set when the service has answered and the admin must still give their password here: (issuer, id, email).
    waiting_for: Optional[tuple[str, str, str]] = None
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    browser: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(64))
    started: float = field(default_factory=time.monotonic)


_lock = threading.Lock()
_kept: dict[str, Attempt] = {}            # by state, oldest first
_held: Counter[str] = Counter()           # how many each address has


def _drop(state: str) -> Optional[Attempt]:
    attempt = _kept.pop(state, None)
    if attempt is not None:
        where = site(attempt.address)
        _held[where] -= 1
        if _held[where] <= 0:
            del _held[where]
    return attempt


def keep(attempt: Attempt) -> Attempt:
    where = site(attempt.address)
    with _lock:
        while _kept and time.monotonic() - next(iter(_kept.values())).started > KEEP_SECONDS:
            _drop(next(iter(_kept)))
        if _held[where] >= MAX_EACH:
            _drop(next(state for state, kept in _kept.items() if site(kept.address) == where))
        if len(_kept) >= MAX_ATTEMPTS:
            _drop(next(iter(_kept)))
        _kept[attempt.state] = attempt
        _held[where] += 1
    return attempt


def _usable(attempt: Optional[Attempt], browser: str) -> bool:
    return (attempt is not None and time.monotonic() - attempt.started <= KEEP_SECONDS
            and hmac.compare_digest(attempt.browser.encode(), browser.encode("utf-8", "replace")))


def take(state: str, browser: str) -> Optional[Attempt]:
    """The attempt this answer belongs to, once. None when it is unknown, late, used, or another browser's; one
    from another browser is left for its own."""
    with _lock:
        attempt = _kept.get(state)
        if not _usable(attempt, browser) or attempt.waiting_for is not None:
            return None
        return _drop(state)


def waiting(browser: str) -> Optional[Attempt]:
    """The answered log in that waits for this browser's admin to give their password."""
    with _lock:
        return next((a for a in _kept.values() if a.waiting_for is not None and _usable(a, browser)), None)


def finish(attempt: Attempt) -> bool:
    """Ends a waiting log in. False when something else ended it first."""
    with _lock:
        return _drop(attempt.state) is not None


def reset_all() -> None:
    """For tests."""
    with _lock:
        _kept.clear()
        _held.clear()
