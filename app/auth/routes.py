"""Sign-in routes. Route names follow v1 `auth/routes.py`; bodies follow
`docs/api-contract.md`.

A password is always checked with no transaction open: the check is slow, and
the database's one write lock would hold up every save meanwhile. The write
that follows is short, and first makes sure the account has not changed."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import db
from app.auth import config, lockout, passwords, sessions, startup, store
from app.utils.runtime import on_azure
from app.auth.deps import current_user
from app.auth.sso import settings as firm_account

logger = logging.getLogger(__name__)
router = APIRouter()

# The same words for an unknown email and a wrong password, so the reply does
# not reveal which emails have accounts.
_LOGIN_FAILED = "The email or password is wrong."
_LOCKED = "Too many attempts. Try again in a few minutes."


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str


class ChangePasswordBody(BaseModel):
    current_password: str = ""
    new_password: str


def _error(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


def client_address(request: Request) -> str:
    """The address the lockout counts failures against and the audit log keeps. On Azure every request comes
    through its front end, which adds the address it saw as the last X-Forwarded-For entry, on the last line
    when there are several. The entries before it are whatever the sender wrote, and uvicorn's
    `--proxy-headers` takes the first one, so a person could dodge the lockout by changing the header."""
    if on_azure():
        last = ",".join(request.headers.getlist("x-forwarded-for")).split(",")[-1].strip()
        if last:
            return _without_port(last)
    return request.client.host if request.client else ""


def _without_port(address: str) -> str:
    """`1.2.3.4:5678` -> `1.2.3.4`, `[2001:db8::1]:443` -> `2001:db8::1`. Azure adds the port,
    and each connection's port differs, so keeping it would make every attempt a new person."""
    if address.startswith("["):
        return address[1:].split("]", 1)[0]
    if address.count(":") == 1:
        return address.split(":", 1)[0]
    return address


def short_email(email: str) -> str:
    """Enough to recognise a colleague in the server log, not enough to list who has an account."""
    name, _, domain = email.strip().partition("@")
    return f"{name[:2]}…@{domain[:60]}"


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=config.cookie_name(), httponly=True, secure=config.secure_cookies(),
        samesite="lax", path="/",
    )


@router.post("/api/auth/login/password")
def login_password(request: Request, body: LoginBody):
    address = client_address(request)
    with lockout.place(address):
        attempt = lockout.sign_in(body.email, address)
        if attempt is None:
            return _error(429, _LOCKED)
        with lockout.not_a_guess_on_error(attempt):
            with db.connect() as conn:
                user = store.fetch_user(conn, body.email)
                allowed = user is not None and firm_account.may_use_password(conn, user)
            # The answer to someone who may not use a password does not say so: it would tell a stranger who
            # the admins are.
            if right_password(user if allowed else None, body.password):
                return _sign_in(user, body.password, address, attempt)
        return sign_in_failed(body.email, address, attempt, user)


def right_password(user: Optional[store.User], password: str) -> bool:
    """Takes as long for no account, a disabled one or one without a password, so the time tells nothing."""
    if user is None or user.disabled or not user.has_password:
        passwords.dummy_verify(password)
        return False
    return passwords.verify_password(user.password_hash, password)


def expired_temporary_password(user: store.User) -> Optional[JSONResponse]:
    """The refusal when the password that was right is a temporary one that has run out, else None."""
    if not sessions.temporary_password_ran_out(user):
        return None
    logger.warning("Refused an expired temporary password for %s.", short_email(user.email))
    return _error(403, f"This temporary password has expired. {startup.after_expiry(user.email)}")


def _sign_in(user: store.User, password: str, address: str, attempt: lockout.Attempt) -> JSONResponse:
    """The password was right: open a session, unless it is a temporary one that has run out."""
    if (refused := expired_temporary_password(user)) is not None:
        lockout.succeeded(attempt)
        return refused
    new_hash = passwords.hash_password(password) if passwords.needs_rehash(user.password_hash) else None
    idle_seconds = config.idle_timeout_seconds()
    with db.connect(immediate=True) as conn:
        if not unchanged(conn, user):
            return _error(401, _LOGIN_FAILED)
        if new_hash:
            store.rehash_password(conn, user.email, new_hash)
        cookie_value = sessions.open_session(conn, user.email, store.PASSWORD, address, idle_seconds)
    response = JSONResponse(content={"user": user.public()})
    sessions.set_session_cookie(response, cookie_value)
    lockout.succeeded(attempt)
    return response


def unchanged(conn, checked: store.User) -> bool:
    """The account is still enabled, has the password that was just checked and may still use it."""
    account = store.fetch_user(conn, checked.email)
    return (account is not None and not account.disabled and account.password_hash == checked.password_hash
            and firm_account.may_use_password(conn, account))


def sign_in_failed(email: str, address: str, attempt: lockout.Attempt, user: Optional[store.User],
                   sentence: str = _LOGIN_FAILED) -> JSONResponse:
    """Each failure is a line in the server log. A lockout is one audit row, not one per attempt, so nobody
    can fill the log from outside; an email with no account is not written there at all."""
    logger.warning("Failed sign-in for %s from %s.", short_email(email), address)
    if "address" in attempt.filled or "site" in attempt.filled:
        locked = address if "address" in attempt.filled else lockout.site(address)
        logger.warning("Sign-in from %s is locked: too many failures.", locked)
        _audit_lockout("unknown", locked, {"address": address})
    elif "email" in attempt.filled and user is not None and not user.disabled and user.has_password:
        _audit_lockout(user.email, user.email, {"address": address})
    return _error(401, sentence)


def _audit_lockout(actor: str, target: str, detail: Optional[dict], action: str = "sign_in_locked") -> None:
    with db.connect(immediate=True) as conn:
        store.add_audit(conn, actor, action, target, detail)


@router.get("/api/auth/me")
def me(user: store.User = Depends(current_user)):
    return {"user": user.public()}


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request, user: store.User = Depends(current_user)):
    session_id = getattr(request.state, "session_id", None)
    if session_id:
        with db.connect(immediate=True) as conn:
            store.delete_session(conn, session_id)
            store.add_audit(conn, user.email, "sign_out", user.email, {"address": client_address(request)})
    response = Response(status_code=204)
    clear_session_cookie(response)
    return response


@router.post("/api/auth/change-password", status_code=204)
def change_password(request: Request, body: ChangePasswordBody, user: store.User = Depends(current_user)):
    """Change my own password. Asks for the current one, except after an
    admin-issued temporary password, which this session was just opened with.
    Every session of mine ends, and this browser gets a new one: whoever else
    is signed in as me does not keep access."""
    if config.dev_bypass_active():
        return _error(400, "Passwords cannot be changed in development sign-in mode.")
    if (reason := passwords.refusal(body.new_password, user.email)) is not None:
        return _error(422, reason)
    with lockout.place(client_address(request)):
        return _change_password(body, user, request.state.session_id)


def _change_password(body: ChangePasswordBody, user: store.User, session_id: str) -> Response:
    with db.connect() as conn:
        account = store.fetch_user(conn, user.email)
        allowed = account is not None and firm_account.may_use_password(conn, account)
    if account is None:
        return _error(401, "Please sign in.")
    if not allowed:
        return _error(403, "You log in with your firm account, so there is no password to change.")
    # Someone who has just logged in with the temporary password need not give it again.
    came_with_temporary = user.must_change_password and account.must_change_password
    if not came_with_temporary and (refused := _check_current(account, body.current_password)) is not None:
        return refused
    if not came_with_temporary and (expired := expired_temporary_password(account)) is not None:
        return expired   # no good at login, so no proof here
    # However they came in: kept as it is, a password an admin gave out would count as their own.
    if account.must_change_password and passwords.verify_password(account.password_hash, body.new_password):
        return _error(422, "Choose a password different from the temporary one.")
    new_hash = passwords.hash_password(body.new_password)

    with db.connect(immediate=True) as conn:
        if not unchanged(conn, account):
            return _error(409, "Your password was changed somewhere else. Sign in again.")
        session = store.fetch_session(conn, session_id)
        if session is None:   # signed out while the password was being checked
            return _error(401, "Please sign in.")
        store.set_password(conn, account.email, new_hash, must_change_password=False)
        store.add_audit(conn, account.email, "password_changed", account.email)
        cookie_value = sessions.create_session(conn, account.email, session.method)
    response = Response(status_code=204)
    sessions.set_session_cookie(response, cookie_value)
    return response


def _check_current(account: store.User, password: str) -> Optional[JSONResponse]:
    """The refusal when the current password is wrong or was guessed at too often, else None."""
    attempt = lockout.password_check(account.email)
    if attempt is None:
        return _error(429, _LOCKED)
    with lockout.not_a_guess_on_error(attempt):
        right = passwords.verify_password(account.password_hash, password)
    if right:
        lockout.succeeded(attempt)
        return None
    if attempt.filled:
        _audit_lockout(account.email, account.email, None, "password_check_locked")
    # 403, not 401: the session is fine; only the re-check failed.
    return _error(403, "The current password is wrong.")
