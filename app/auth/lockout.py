"""Brute-force lockout for the password login. Ported from v1 `auth/lockout.py`.

An attempt is counted before the password is checked, in one step with the
question "is this locked?", so many guesses sent at once cannot all slip in
under the limit. A right password takes its attempt back.

Four counts, each for one lockout time:

- an email from one address: the Settings limit. A colleague signing in as
  the same person from elsewhere is not touched.
- one address, across all emails: several times that, so an office behind one
  address can mistype now and then, and one sender cannot try a password on
  everyone.
- one IPv6 /48, the most a single customer usually holds: several times that
  again. Some providers put thousands of strangers in one /48, so it is wide
  enough that only a sender working through its addresses fills it.
- the current-password check of a signed-in person: the Settings limit.

There is deliberately no count for an email across all addresses: anyone
could run it up from outside and lock or slow a colleague's sign-in.

Apart from the counts, one address has only a few passwords being checked at
a time (`place`), right ones included, so it cannot fill the line in
`passwords.py` that everyone waits in.

The store is in memory, which holds because the app runs as one process. On
Azure the address is the one Azure's front end saw (`routes.client_address`),
not one the sender can write.
"""
from __future__ import annotations

import ipaddress
import threading
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Optional

from app.auth import config, passwords

ADDRESS_TIMES = 10   # an address may fail this many times the limit for one email
SITE_TIMES = 10      # and an IPv6 /48 this many times the limit for one address
# Passwords being checked at once for one address, of the 12 places in `passwords.py`: even two addresses leave
# room for someone else. A check takes a fraction of a second, so an office signing in together stays under it.
PLACES_EACH = 5
MAX_ENTRIES = 20_000
_MAX_KEY_PART = 254
_SWEEP_SECONDS = 60.0

Key = tuple[str, str, str]   # what is counted, email, network


@dataclass
class _Count:
    failures: int
    started: float
    locked_until: float = 0.0


@dataclass(frozen=True)
class Attempt:
    """One counted attempt: the counts it added to, and which of them it filled."""
    limits: tuple[tuple[Key, int], ...]
    filled: tuple[str, ...]


_lock = threading.Lock()
_state: dict[Key, _Count] = {}
_swept = 0.0
_in_place: Counter[str] = Counter()


def network(address: str) -> str:
    """Who an address belongs to. An IPv6 customer holds a whole /64, so a new address in it is not a new person."""
    return _block(address, 64)


def site(address: str) -> str:
    """The IPv6 /48 an address is in, which one customer can hold whole. An IPv4 address stands for itself."""
    return _block(address, 48)


def _block(address: str, bits: int) -> str:
    try:
        parsed = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return address
    parsed = getattr(parsed, "ipv4_mapped", None) or parsed
    return str(parsed) if parsed.version == 4 else str(ipaddress.ip_network((int(parsed), bits), strict=False))


@contextmanager
def place(address: str) -> Iterator[None]:
    """Held while one address has a password checked. Raises `passwords.Busy` when it has `PLACES_EACH` already."""
    where = site(address or "")[:_MAX_KEY_PART]
    with _lock:
        if _in_place[where] >= PLACES_EACH:
            raise passwords.Busy
        _in_place[where] += 1
    try:
        yield
    finally:
        with _lock:
            _in_place[where] -= 1
            if not _in_place[where]:
                del _in_place[where]


def _key(kind: str, email: str, address: str) -> Key:
    return (kind, (email or "").strip().lower()[:_MAX_KEY_PART], network(address or "")[:_MAX_KEY_PART])


def sign_in(email: str, address: str) -> Optional[Attempt]:
    """Count one sign-in attempt. None when it is locked out, and then nothing is counted."""
    limit = config.login_max_attempts()
    counts = [(_key("email", email, address), limit), (_key("address", "", address), limit * ADDRESS_TIMES)]
    if site(address or "") != network(address or ""):
        counts.append((("site", "", site(address)), limit * ADDRESS_TIMES * SITE_TIMES))
    return _reserve(*counts)


def password_check(email: str) -> Optional[Attempt]:
    """Count one current-password check by a signed-in person."""
    return _reserve((_key("password", email, ""), config.login_max_attempts()))


def _reserve(*limits: tuple[Key, int]) -> Optional[Attempt]:
    window = float(config.login_lockout_seconds())
    now = time.monotonic()
    with _lock:
        _forget_expired(now, window)
        if any(key in _state and now < _state[key].locked_until for key, _ in limits):
            return None
        filled = []
        for key, limit in limits:
            count = _state.pop(key, None)
            if count is None or now - count.started > window:
                count = _Count(0, now)
            count.failures += 1
            if count.failures >= limit:
                count.locked_until = now + window
                filled.append(key[0])
            _state[key] = count   # popped and added again, so the first entry is the longest untouched
        while len(_state) > MAX_ENTRIES:
            del _state[next(iter(_state))]
    return Attempt(limits, tuple(filled))


def release(attempt: Attempt) -> None:
    """The attempt was no guess: take it back."""
    with _lock:
        for key, limit in attempt.limits:
            count = _state.get(key)
            if count is None:
                continue
            count.failures -= 1
            if count.failures <= 0:
                del _state[key]
            elif count.failures < limit:
                count.locked_until = 0.0


@contextmanager
def not_a_guess_on_error(attempt: Attempt) -> Iterator[None]:
    """A check the server could not finish (too busy, a locked database) says nothing about the password."""
    try:
        yield
    except BaseException:
        release(attempt)
        raise


def succeeded(attempt: Attempt) -> None:
    """The password was right: forget the person's failures. The address's other failures stay, or one known
    account would let a sender start again at will."""
    release(attempt)
    with _lock:
        _state.pop(attempt.limits[0][0], None)


def _forget_expired(now: float, window: float) -> None:
    """Drop entries whose count window and lock have both run out, so the list
    cannot grow without end. Called with `_lock` held, at most once a minute."""
    global _swept
    if 0 <= now - _swept < _SWEEP_SECONDS:
        return
    _swept = now
    for key in [k for k, c in _state.items() if now - c.started > window and now >= c.locked_until]:
        del _state[key]


def reset_all() -> None:
    """For tests."""
    global _swept
    with _lock:
        _state.clear()
        _swept = 0.0
