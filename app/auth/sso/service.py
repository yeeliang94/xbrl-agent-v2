"""Talking to the firm's sign-in service: OpenID Connect, the authorization code flow with PKCE.

`login_address` is where the browser is sent. `identify` swaps the code it comes back with for a signed
statement of who logged in, checks that statement and returns the person. Nothing the service gives is kept.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote, urlencode, urlsplit

import httpx
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet

from app.auth import store
from app.auth.lockout import site
from app.auth.sso import settings
from app.auth.sso.attempts import Attempt
from app.auth.sso.settings import Service

logger = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(10.0, connect=5.0)   # for each wait
_CALL_SECONDS = 20.0                          # for a whole call, however slowly it answers
_KEEP_SECONDS = 3600.0        # how long the service's description and keys are reused
_KEEP_FAILURE_SECONDS = 5.0   # after a failure the open `start` route does not ask again on every request
# Codes being swapped at once, in all and for one address. A swap takes a moment, so an office logging in together
# stays under it; while the service hangs, nobody can hold more calls open than this.
SWAPS_AT_ONCE, SWAPS_EACH = 100, 30
_MAX_ANSWER = 512 * 1024
_MAX_TOKEN = 32 * 1024
_CLOCK_LEEWAY = 60
# Signed with the service's private key only: "none", and the methods keyed with a shared secret, are never taken.
_SIGNATURES = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]
_GOOGLE = "https://accounts.google.com"


class ServiceError(Exception):
    """The log in cannot go on. `code` says why, for the login page (`web/src/pages/LoginPage.tsx` has the
    words); `sentence` is for an admin testing settings."""

    def __init__(self, code: str, sentence: str) -> None:
        super().__init__(sentence)
        self.code, self.sentence = code, sentence


@dataclass(frozen=True)
class Person:
    issuer: str
    subject: str
    email: str


@dataclass(frozen=True)
class _Description:
    issuer: str
    login: str
    token: str
    keys: str
    secret_in_body: bool
    can_choose_account: bool


def _down(sentence: str = "The firm's service did not answer.") -> ServiceError:
    return ServiceError("unavailable", sentence)


def _not_valid(why: str) -> ServiceError:
    """`why` goes in the server log. It names the check, never what was sent."""
    logger.warning("Refused the firm service's answer: %s", why)
    return ServiceError("unavailable", "The firm's service gave an answer that could not be trusted.")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)


async def _ask(method: str, address: str, **sent: Any) -> tuple[int, dict]:
    """The status and JSON object of an answer. A redirect is not followed: the secret goes nowhere else."""
    try:
        async with asyncio.timeout(_CALL_SECONDS), _client() as client, client.stream(method, address, **sent) as response:
            body = b""
            async for part in response.aiter_bytes():
                body += part
                if len(body) > _MAX_ANSWER:
                    raise _not_valid("it was too long")
            status = response.status_code
    except (httpx.InvalidURL, UnicodeError) as exc:   # a name no address can have passes the simpler check
        raise ServiceError("unavailable", "The service address cannot be used. Check it with IT.") from exc
    except (httpx.HTTPError, TimeoutError) as exc:
        logger.warning("The firm's sign-in service could not be reached: %s", type(exc).__name__)
        raise _down() from exc
    try:
        answer = httpx.Response(status, content=body).json()
    except ValueError:
        answer = None
    return status, answer if isinstance(answer, dict) else {}


# What the service says about itself, and its signing keys -----------------------------------------------

_known: dict[str, tuple[float, Any]] = {}
_asking: dict[str, asyncio.Task] = {}      # the one call under way for each address
_swapping: Counter[str] = Counter()        # codes being swapped, by who sent them


def forget() -> None:
    """For tests, and before a test of settings, which must not pass on something remembered."""
    _known.clear()
    _asking.clear()


async def _remembered(address: str, fetch) -> Any:
    """What `fetch` gives for an address, asked once for everyone who wants it at the time: anyone can begin a log
    in, and while the service hangs each of them would otherwise hold a call of their own open."""
    until, value = _known.get(address, (0.0, None))
    if time.monotonic() < until:
        if isinstance(value, ServiceError):
            raise ServiceError(value.code, value.sentence)
        return value
    asking = _asking.get(address)
    if asking is None or asking.done():
        asking = _asking[address] = asyncio.create_task(_ask_and_keep(address, fetch))
        asking.add_done_callback(lambda ended: ended.cancelled() or ended.exception())   # seen, if all have left
    try:
        return await asyncio.shield(asking)   # one person leaving does not end it for the rest
    except ServiceError as exc:
        raise ServiceError(exc.code, exc.sentence) from None


async def _ask_and_keep(address: str, fetch) -> Any:
    try:
        value = await fetch(address)
    except ServiceError as exc:
        _known[address] = (time.monotonic() + _KEEP_FAILURE_SECONDS, exc)
        raise
    _known[address] = (time.monotonic() + _KEEP_SECONDS, value)
    return value


def _same_address(one: str, other: str) -> bool:
    """Equal but for a port that is https's own, which some services write out."""
    def plain(address: str) -> tuple:
        parts = urlsplit(address)
        return parts.scheme, parts.hostname, parts.port or 443, parts.path.rstrip("/"), parts.query
    return plain(one) == plain(other)


async def _fetch_description(address: str) -> _Description:
    status, told = await _ask("GET", address)
    if status != 200 or not told:
        raise _down("The service address did not give the service's description. Check it with IT.")
    issuer = told.get("issuer")
    ends = [told.get(name) for name in ("authorization_endpoint", "token_endpoint", "jwks_uri")]
    if not all(isinstance(end, str) and settings.is_secure(end) for end in (issuer, *ends)):
        raise _not_valid("its description has an address that is missing or not https")
    if not _same_address(issuer.rstrip("/") + settings.DISCOVERY_PATH, address):
        raise _not_valid("its description names another issuer")
    methods = told.get("token_endpoint_auth_methods_supported")
    methods = methods if isinstance(methods, list) else ["client_secret_basic"]   # the standard's own default
    prompts = told.get("prompt_values_supported")
    return _Description(issuer, *ends, secret_in_body="client_secret_post" in methods,
                        can_choose_account=not isinstance(prompts, list) or "select_account" in prompts)


async def _fetch_keys(address: str) -> KeySet:
    status, told = await _ask("GET", address)
    # Public keys for signing only; one of a kind this app does not know is passed over.
    keys = told.get("keys")
    usable = [key for key in (keys if isinstance(keys, list) else []) if isinstance(key, dict) and key.get("kty") in ("RSA", "EC")
              and key.get("use", "sig") == "sig"]
    if status != 200 or not usable:
        raise _not_valid("its signing keys could not be read")
    try:
        return KeySet.import_key_set({"keys": usable})
    except (JoseError, ValueError, TypeError, KeyError) as exc:
        raise _not_valid("its signing keys could not be read") from exc


# The log in ---------------------------------------------------------------------------------------------

async def login_address(attempt: Attempt) -> str:
    """The firm's sign-in page, for this attempt."""
    told = await _remembered(attempt.service.service_address, _fetch_description)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode()).digest()).rstrip(b"=").decode()
    asked = {"response_type": "code", "response_mode": "query", "scope": "openid email profile",
             "client_id": attempt.service.client_id, "redirect_uri": attempt.service.return_address,
             "state": attempt.state, "nonce": attempt.nonce,
             "code_challenge": challenge, "code_challenge_method": "S256"}
    if told.can_choose_account:   # a shared computer must not log in the last person unasked
        asked["prompt"] = "select_account"
    return told.login + ("&" if urlsplit(told.login).query else "?") + urlencode(asked)


async def identify(attempt: Attempt, code: str) -> Person:
    """Who logged in. `ServiceError` when that cannot be known for certain, or they are not of the firm."""
    told = await _remembered(attempt.service.service_address, _fetch_description)
    token = await _swap(told, attempt, code)
    claims = await _checked(told, attempt, token)
    return _person(attempt.service, claims)


async def _swap(told: _Description, attempt: Attempt, code: str) -> str:
    """The signed statement (ID token) for a code."""
    client_id, secret = attempt.service.client_id, settings.secret()
    sent = {"grant_type": "authorization_code", "code": code, "redirect_uri": attempt.service.return_address,
            "code_verifier": attempt.verifier}
    if told.secret_in_body:
        extra: dict[str, Any] = {"data": {**sent, "client_id": client_id, "client_secret": secret}}
    else:
        extra = {"data": sent, "auth": (quote(client_id, safe=""), quote(secret, safe=""))}
    where = site(attempt.address)
    if _swapping[where] >= SWAPS_EACH or _swapping.total() >= SWAPS_AT_ONCE:
        logger.warning("Too many firm account log ins are waiting for an answer, so one more was refused.")
        raise _down("The firm's service is slow to answer. Try again in a minute.")
    _swapping[where] += 1
    try:
        status, answer = await _ask("POST", told.token, headers={"Accept": "application/json"}, **extra)
    finally:
        _swapping[where] -= 1
        if not _swapping[where]:
            del _swapping[where]
    token = answer.get("id_token")
    if status == 200 and isinstance(token, str) and len(token) <= _MAX_TOKEN:
        return token
    error = answer.get("error") if answer.get("error") in ("invalid_client", "invalid_grant") else "no reason known"
    logger.warning("The firm's service did not accept the log in: status %s, %s.", status, error)
    if error == "invalid_client":
        raise ServiceError("unavailable", "The firm's service did not accept the client ID and secret. Check both, "
                                          "then restart the app if the secret changed.")
    if error == "invalid_grant":
        raise ServiceError("unfinished", "The firm's service did not accept the log in. Test again.")
    raise _down("The firm's service did not finish the log in.")


async def _checked(told: _Description, attempt: Attempt, token: str) -> dict:
    client_id = attempt.service.client_id
    rules = jwt.JWTClaimsRegistry(
        leeway=_CLOCK_LEEWAY, iss={"essential": True, "value": told.issuer}, sub={"essential": True},
        aud={"essential": True, "value": client_id}, exp={"essential": True}, iat={"essential": True},
        nonce={"essential": True, "value": attempt.nonce})
    try:
        try:
            claims = await _signed_claims(told, token)
        except InvalidKeyIdError:   # the service changed its keys since they were read
            _known.pop(told.keys, None)
            claims = await _signed_claims(told, token)
        rules.validate(claims)
    except (JoseError, ValueError, TypeError) as exc:
        raise _not_valid(type(exc).__name__) from exc
    # A statement made for several apps names the one that asked for it.
    if claims.get("azp", client_id) != client_id or (isinstance(claims["aud"], list) and len(claims["aud"]) > 1
                                                     and "azp" not in claims):
        raise _not_valid("it was made for another app")
    return claims


async def _signed_claims(told: _Description, token: str) -> dict:
    keys = await _remembered(told.keys, _fetch_keys)
    return jwt.decode(token, keys, algorithms=_SIGNATURES).claims


def _person(service: Service, claims: dict) -> Person:
    subject, email = claims.get("sub"), claims.get("email")
    if not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise _not_valid("it has no id for the person")
    if not isinstance(email, str) or not 0 < len(email) <= 254:
        raise ServiceError("no-email", "The firm's service did not give an email. Ask IT to include it.")
    email = store.normalize_email(email)
    # Google says which organisation an account belongs to. Without one it is a personal account, whatever its email.
    if claims["iss"] == _GOOGLE and str(claims.get("hd") or "").lower() not in service.email_domains:
        raise ServiceError("not-firm", "That is not an account of the firm.")
    if not service.allows(email):
        raise ServiceError("not-firm", "That account's email is not in Email domains.")
    if claims.get("email_verified") is not True:
        raise ServiceError("not-verified", "The firm's service does not say that the email is verified. Ask IT.")
    return Person(claims["iss"], subject, email)


def error_from(answer: Optional[str]) -> ServiceError:
    """What the service sent back in place of a code."""
    if answer == "access_denied":
        return ServiceError("unfinished", "The log in was stopped, or the firm's service does not let this person in.")
    return ServiceError("unavailable", "The firm's service refused the request. Check the client ID and the return "
                                       "address with IT.")
