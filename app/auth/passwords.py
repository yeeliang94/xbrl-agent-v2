"""argon2id password hashing, and which new passwords are accepted. Hashing is
ported from v1 `auth/passwords.py`.

Never hash or verify inside a database transaction: it takes tens of
milliseconds, and a write transaction holds up every save in the app.
"""
from __future__ import annotations

import re
import secrets
import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_ph = PasswordHasher()

MIN_PASSWORD_LEN = 12
MAX_PASSWORD_LEN = 256

# Each check takes 64 MB and a processor, so a few run at once and a few more wait. Any others are turned
# away at once: a waiting check holds one of the threads that every other request needs too.
_AT_ONCE, _IN_LINE, _WAIT_SECONDS = 3, 9, 2.0
_running = threading.BoundedSemaphore(_AT_ONCE)
_places = threading.BoundedSemaphore(_AT_ONCE + _IN_LINE)

# A new password that is one of these words, whatever digits and signs surround it, is guessed first.
_COMMON_WORDS = frozenset("""
    password passwordpassword passw pword passphrase secret topsecret letmein letmeinplease welcome
    welcomewelcome changeme changemenow changethis default temporary temppassword mypassword newpassword
    admin adminadmin administrator superuser root user username login guest test testing testtest
    qwerty qwertyuiop qwertyqwerty qwertyuiopas qwertyuiopasdf asdfghjkl asdfghjklqwe zxcvbnm qazwsx qazwsxedc
    abc abcd abcdef abcdefgh abcdefghij abcdefghijk abcdefghijkl abcabcabcabc iloveyou iloveyouiloveyou
    sunshine princess dragon monkey football baseball superman batman master trustno trustnoone
    summer winter spring autumn monday friday january december company office malaysia kualalumpur
    xbrl xbrlagent xbrlxbrlxbrl xbrlpassword ssm mtool
""".split())
_LONGEST_WORD = max(map(len, _COMMON_WORDS))
_COMMON_NUMBERS = ("01234567890123456789", "12345678901234567890", "98765432109876543210", "123123123123123123",
                   "112233445566778899", "123456123456123456")
_LOOKALIKES = str.maketrans("0134578@$!", "oieastbasi")


class Busy(Exception):
    """Too many passwords are being checked at once."""


@contextmanager
def _slot() -> Iterator[None]:
    if not _places.acquire(blocking=False):
        raise Busy
    try:
        if not _running.acquire(timeout=_WAIT_SECONDS):
            raise Busy
        try:
            yield
        finally:
            _running.release()
    finally:
        _places.release()


def hash_password(password: str) -> str:
    with _slot():
        return _ph.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """True if the password matches. Raises only `Busy`."""
    if not password_hash:
        return False
    with _slot():
        try:
            return _ph.verify(password_hash, password)
        except (VerifyMismatchError, InvalidHashError, UnicodeEncodeError):
            return False


def refusal(password: str, email: str) -> Optional[str]:
    """Why this cannot be a new password, in one sentence, or None. Passwords set earlier are never asked."""
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        return "The new password has characters that cannot be used."
    if len(password) < MIN_PASSWORD_LEN:
        return f"The new password needs at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"The new password can have at most {MAX_PASSWORD_LEN} characters."
    lowered = password.lower()
    if len(set(lowered)) == 1:
        return "The new password repeats one character, so choose another."
    letters = _spellings(lowered)
    if letters & _COMMON_WORDS or (lowered.isdigit() and any(lowered in run for run in _COMMON_NUMBERS)):
        return "The new password is too common, so choose another."
    name = email.split("@", 1)[0].strip().lower()
    if name and (name in lowered if len(name) >= 4 else name in letters):
        return "The new password contains your email name, so choose another."
    return None


def _spellings(lowered: str) -> set[str]:
    """The words a password may be read as: its letters alone, or with look-alikes read as letters. Digits and
    signs around the word may belong to it ("@dmin2026") or not ("p@ssw0rd2026"), so any number of them count."""
    before, inner, after = re.fullmatch(r"([^a-z]*)(.*?)([^a-z]*)", lowered, re.DOTALL).groups()
    plain, start, middle, end = (re.sub(r"[^a-z]", "", text) for text in (
        inner, *(part.translate(_LOOKALIKES) for part in (before, inner, after))))
    if not inner:
        return {plain}   # no letter at all: a number, not a word
    start, end = start[-_LONGEST_WORD:], end[:_LONGEST_WORD]
    return {plain} | {start[i:] + middle + end[:j] for i in range(len(start) + 1) for j in range(len(end) + 1)}


def needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


# Verified on the unknown-email path so it takes as long as a real check and
# timing does not reveal which emails have accounts.
_DUMMY_HASH = _ph.hash(secrets.token_urlsafe(32))

# No 0/O or 1/l/I, so a temporary password can be read aloud or copied by hand.
_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def dummy_verify(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def generate_temporary_password() -> str:
    """For example `k7Qm-2xP9-vRaT`: three groups of four (about 69 bits)."""
    return "-".join(
        "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(4)) for _ in range(3)
    )
