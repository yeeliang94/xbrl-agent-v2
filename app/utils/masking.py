"""Mask secrets in any text the app keeps: the server log, a model call's
error, a page record's error and everything in a traces zip.

Two guards. First, the exact value of every secret read from the
environment (`.env` holds only secrets, so each key, password, token and the
gateway address, whole or its host name alone) is replaced wherever it appears. Second, anything shaped
like a key is masked even when its value is not known here: `sk-` keys,
Bearer and Basic authorisation, `api_key=...` and JSON fields such as
`"api_key": "..."`, and a password inside an address.

Every log line and every traces zip goes through here, web addresses anyone can send included, so a pattern
must take time in proportion to the text: no unbounded repeat before the part that decides a match.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

MASK = "[masked]"
# Environment names whose values are secrets.
_SECRET_NAME = re.compile(r"(?i)(_API_KEY|_KEY|_SECRET|_PASSWORD|_TOKEN|^LLM_PROXY_URL|_PROXY)$")
# Names whose value is a web address: its host alone appears in connection and certificate errors.
_ADDRESS_NAME = re.compile(r"(?i)(^LLM_PROXY_URL|_PROXY)$")
_LOOPBACK = ("localhost", "127.0.0.1", "::1")
# A value shorter than this is too common to replace safely (and is no real secret).
_MIN_SECRET_LENGTH = 8

_SHAPES = (
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{4})[A-Za-z0-9_-]{8,}"), r"\1" + MASK),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1" + MASK),
    (re.compile(r"(?i)\b(basic\s+)[A-Za-z0-9+/=]{8,}"), r"\1" + MASK),
    (re.compile(r'(?i)("(?:[a-z_-]{0,40}api[_-]?key|authorization|x-api-key|password|secret|token|access_token)"\s*:\s*")'
                r'[^"]+(")'), r"\1" + MASK + r"\2"),
    (re.compile(r"(?i)\b((?:api[_-]?key|password|secret|token)\s*[=:]\s*)[^\s\"',;&]+"), r"\1" + MASK),
    (re.compile(r"(://[^\s/:@]+:)[^\s/@]+(@)"), r"\1" + MASK + r"\2"),
)


def _address_forms(address: str) -> set[str]:
    """The address without its closing slash, and its host name as written and in lower case."""
    try:
        host = urlsplit(address).hostname or ""
    except ValueError:
        host = ""
    forms = {address.rstrip("/")}
    if host and host not in _LOOPBACK:
        at = address.lower().find(host)
        forms |= {host, address[at:at + len(host)]}
    return forms


def secret_values() -> list[str]:
    """The values of the secrets in the environment, longest first."""
    values = set()
    for name, value in os.environ.items():
        if _SECRET_NAME.search(name) and name.upper() != "NO_PROXY":
            values.add(value.strip())
            if _ADDRESS_NAME.search(name):
                values |= _address_forms(value.strip())
    return sorted((v for v in values if len(v) >= _MIN_SECRET_LENGTH), key=len, reverse=True)


def mask(text: str) -> str:
    if not text:
        return text
    for value in secret_values():
        if value in text:
            text = text.replace(value, MASK)
    for pattern, replacement in _SHAPES:
        text = pattern.sub(replacement, text)
    return text
