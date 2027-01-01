"""Log in with the firm account (docs/go-live-plan.md, C4): the ways in, and the admin's settings for it.

A browser goes to `start`, then the firm's sign-in page, then `callback`. Those two answer a browser that is
moving between pages, so every refusal is a page change to the login page with a code from a fixed list, never
the service's own words. The calls to the service wait on the event loop, so a slow one holds no server thread.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from app import db
from app.auth import config, lockout, passwords, routes as login, sessions, store
from app.auth.deps import require_admin
from app.auth.sso import attempts, service, settings
from app.auth.sso.attempts import Attempt
from app.auth.sso.service import Person, ServiceError
from app.db import copies

logger = logging.getLogger(__name__)
router = APIRouter()

SETTINGS_PAGE = "/#/settings/system"


class ConnectBody(BaseModel):
    password: str


class TestBody(BaseModel):
    app_address: str = Field("", max_length=500)
    service_address: str = Field("", max_length=500)
    client_id: str = Field("", max_length=500)
    email_domains: str = Field("", max_length=5000)


class SwitchBody(BaseModel):
    on: bool


def _error(status: int, detail: str, field: Optional[str] = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail, **({"field": field} if field else {})})


# The cookie that ties a log in to the browser that began it ---------------------------------------------

def _cookie_name() -> str:
    return "__Host-xbrl_firm_log_in" if config.secure_cookies() else "xbrl_firm_log_in"


def _give_key(response: Response, attempt: Attempt) -> None:
    # Lax: the browser sends it when the firm's page sends the person back, and on no request another site makes.
    response.set_cookie(_cookie_name(), attempt.browser, max_age=attempts.KEEP_SECONDS, httponly=True,
                        secure=config.secure_cookies(), samesite="lax", path="/")


def _take_key(response: Response) -> None:
    response.delete_cookie(_cookie_name(), httponly=True, secure=config.secure_cookies(), samesite="lax", path="/")


def _go(address: str) -> RedirectResponse:
    return RedirectResponse(address, status_code=303)


def _back_to_login(code: str) -> RedirectResponse:
    response = _go(f"/#/login/{code}")
    _take_key(response)
    return response


def _refused(who: str, why: str) -> None:
    """One line for a log in that did not go through. Only a refused person of the firm is in the audit log too."""
    logger.warning("Refused a firm account log in, %s: %s.", who, why)


# Logging in ---------------------------------------------------------------------------------------------

@router.get("/api/auth/methods")
def methods():
    """What the login page offers. Open, so it says nothing else."""
    with db.connect() as conn:
        return {"firm_account": settings.is_on(conn)}


@router.get("/api/auth/sso/start")
async def start(request: Request):
    saved = await asyncio.to_thread(_saved)
    if not saved.on:
        return _back_to_login("off")
    if not settings.secret():
        _refused("everyone", f"{settings.SECRET_NAME} is missing from .env")
        return _back_to_login("unavailable")
    attempt = attempts.keep(Attempt(saved.service, login.client_address(request)))
    try:
        response = _go(await service.login_address(attempt))
    except ServiceError as exc:
        attempts.take(attempt.state, attempt.browser)
        return _back_to_login(exc.code)
    _give_key(response, attempt)
    return response


def _saved() -> settings.Saved:
    with db.connect() as conn:
        return settings.read(conn)


@router.get("/api/auth/sso/callback")
async def callback(request: Request, state: str = "", code: str = "", error: Optional[str] = None):
    attempt = attempts.take(state, request.cookies.get(_cookie_name(), ""))
    if attempt is None:
        _refused(f"from {login.client_address(request)}", "unknown, late or already used")
        # The cookie stays: it may belong to a log in under way in another tab.
        return _go("/#/login/unfinished")
    try:
        if error is not None or not code:
            raise service.error_from(error)
        person = await service.identify(attempt, code)
    except ServiceError as exc:
        _refused(f"from {attempt.address}", exc.code)
        if attempt.testing_email:
            return await asyncio.to_thread(_test_failed, attempt, exc.sentence)
        return _back_to_login(exc.code)
    finish = _finish_test if attempt.testing_email else _finish_log_in
    return await _saved_for_certain(request, attempt, lambda: finish(request, attempt, person))


async def _saved_for_certain(request: Request, attempt: Attempt, work: Callable[[], tuple[Response, bool]]) -> Response:
    """`confirm_azure_write` in app/main.py leaves a GET alone, but this one saves. On Azure the same two checks:
    this server still owns the database, and what was saved has reached the copy. `work` gives its answer and
    whether the person got what they came for: a refusal keeps its own reason, whatever became of the copy."""
    on_copies = getattr(request.app.state, "azure_copies", False)
    if on_copies and not await asyncio.to_thread(copies.can_write):
        return _not_kept(attempt, "The server is changing, so nothing was saved. Test again in a minute.")
    response, done = await asyncio.to_thread(work)
    if done and on_copies and not await copies.write_confirmed():
        return _not_kept(attempt, "The log in worked and these settings are in use, but keeping them could not be "
                                  "confirmed. Test again.")
    return response


def _not_kept(attempt: Attempt, sentence: str) -> Response:
    _refused(f"from {attempt.address}", "the database copy could not be confirmed")
    return _test_failed(attempt, sentence) if attempt.testing_email else _back_to_login("unavailable")


def _finish_log_in(request: Request, attempt: Attempt, person: Person) -> tuple[Response, bool]:
    idle_seconds = config.idle_timeout_seconds()
    with db.connect(immediate=True) as conn:
        # What the person was checked against must still be what the admins want.
        saved = settings.read(conn)
        if not saved.on or saved.service != attempt.service:
            _refused(f"from {attempt.address}", "the settings changed meanwhile")
            return _back_to_login("unfinished" if saved.on else "off"), False
        user = store.fetch_user_by_firm_id(conn, person.issuer, person.subject)
        connected = user is not None
        if user is None:
            user = store.fetch_user(conn, person.email)
        if (code := _why_not(user, connected)) is not None:
            _refused(login.short_email(person.email), code)
            store.add_audit(conn, person.email, "sign_in_refused", person.email,
                            {"address": attempt.address, "reason": code})
            return _back_to_login(code), False
        if not connected and user.is_admin and user.has_password:
            # An email address can pass to someone new at the firm. For an admin account that is not enough.
            waiting = attempts.keep(Attempt(attempt.service, attempt.address,
                                            waiting_for=(person.issuer, person.subject, user.email)))
            response = _go("/#/login/connect")
            _give_key(response, waiting)
            return response, True
        if not connected:
            _connect(conn, user.email, person.issuer, person.subject, attempt.address)
        cookie = sessions.open_session(conn, user.email, store.FIRM, attempt.address, idle_seconds)
    response = _go("/")
    _take_key(response)
    sessions.set_session_cookie(response, cookie)
    return response, True


def _why_not(user: Optional[store.User], connected: bool) -> Optional[str]:
    if user is None:
        return "no-account"
    if user.disabled:
        return "disabled"
    if not connected and user.firm_id is not None:
        return "other-account"
    return None


def _connect(conn, email: str, issuer: str, subject: str, address: str) -> None:
    store.connect_firm_account(conn, email, issuer, subject)
    store.add_audit(conn, email, "sign_in_connected", email, {"address": address})


@router.post("/api/auth/sso/connect")
def connect(request: Request, body: ConnectBody):
    """An admin's first firm account log in: their password here, once, connects the two."""
    waiting = attempts.waiting(request.cookies.get(_cookie_name(), ""))
    if waiting is None:
        return _error(409, "That log in took too long. Start again.")
    issuer, subject, email = waiting.waiting_for
    address = login.client_address(request)
    with lockout.place(address):
        attempt = lockout.sign_in(email, address)
        if attempt is None:
            return _error(429, "Too many attempts. Try again in a few minutes.")
        with lockout.not_a_guess_on_error(attempt):
            with db.connect() as conn:
                user = store.fetch_user(conn, email)
            if not login.right_password(user, body.password):
                return login.sign_in_failed(email, address, attempt, user, "The password is wrong.")
    if (expired := login.expired_temporary_password(user)) is not None:
        lockout.succeeded(attempt)
        return expired
    idle_seconds = config.idle_timeout_seconds()
    with db.connect(immediate=True) as conn:
        now = store.fetch_user(conn, email)
        taken = store.fetch_user_by_firm_id(conn, issuer, subject)
        saved = settings.read(conn)
        if (not saved.on or saved.service != waiting.service or not login.unchanged(conn, user)
                or now.firm_id is not None or taken is not None or not attempts.finish(waiting)):
            _refused(login.short_email(email), "the account or the settings changed meanwhile")
            return _error(409, "Something changed meanwhile. Start again.")
        _connect(conn, email, issuer, subject, address)
        cookie = sessions.open_session(conn, email, store.FIRM, address, idle_seconds)
        now.must_change_password = False
    lockout.succeeded(attempt)
    response = JSONResponse(content={"user": now.public()})
    _take_key(response)
    sessions.set_session_cookie(response, cookie)
    return response


# The admin's settings -----------------------------------------------------------------------------------

# Each admin's last test, when it failed, with what was typed: the page shows both after the trip to the firm's page.
_failed: dict[str, dict[str, Any]] = {}


def _view(admin: store.User) -> dict[str, Any]:
    with db.connect() as conn:
        saved = settings.read(conn)
        without = store.count_without_password(conn)
    fields = saved.service.as_fields() if saved.service else dict.fromkeys(settings.LABELS, "")
    return {"on": saved.on, "fields": fields, "secret_found": bool(settings.secret()), "passed_at": saved.tested_at,
            "failed": _failed.get(admin.email), "people_without_password": without}


@router.get("/api/admin/firm-account")
def read_settings(admin: store.User = Depends(require_admin)):
    return _view(admin)


@router.put("/api/admin/firm-account")
def switch(body: SwitchBody, admin: store.User = Depends(require_admin)):
    try:
        with db.connect(immediate=True) as conn:
            settings.switch(conn, body.on, admin.email)
    except settings.Refused as exc:
        return _error(409, str(exc))
    return _view(admin)


@router.post("/api/admin/firm-account/test")
async def test(request: Request, body: TestBody, admin: store.User = Depends(require_admin)):
    """Begins a log in with the settings as typed. Only its success saves them (`_finish_test`)."""
    session_id = getattr(request.state, "session_id", None)
    if session_id is None:
        return _error(400, "Firm account log in cannot be tested in development sign-in mode.")
    try:
        checked = settings.check(body.model_dump())
        settings.expect_secret()
    except settings.Refused as exc:
        return _error(422, str(exc), exc.field)
    service.forget()
    attempt = attempts.keep(Attempt(checked, login.client_address(request), testing_email=admin.email,
                                    testing_session=session_id))
    try:
        response = JSONResponse({"address": await service.login_address(attempt)})
    except ServiceError as exc:
        attempts.take(attempt.state, attempt.browser)
        return _error(422, exc.sentence)
    _failed.pop(admin.email, None)
    _give_key(response, attempt)
    return response


def _test_failed(attempt: Attempt, sentence: str) -> Response:
    """Back to Settings, which shows why and what was typed."""
    logger.warning("A test of the firm account settings by %s failed.", login.short_email(attempt.testing_email))
    _failed[attempt.testing_email] = {"at": db.now(), "sentence": sentence, "fields": attempt.service.as_fields()}
    response = _go(SETTINGS_PAGE)
    _take_key(response)
    return response


def _finish_test(request: Request, attempt: Attempt, person: Person) -> tuple[Response, bool]:
    """Saves settings that worked, for the admin who began the test, in the session they began it from."""
    with db.connect(immediate=True) as conn:
        session, admin, _ = sessions.resolve(conn, request.cookies.get(config.cookie_name()))
        if session is None or session.id != attempt.testing_session or not admin.is_admin:
            return _test_failed(attempt, "Your session here changed during the test. Test again."), False
        if person.email != admin.email:
            return _test_failed(attempt, f"Log in with the firm account of {admin.email} to test."), False
        kept = settings.knows_people_by(settings.read(conn), attempt.service, person.issuer)
        owner = store.fetch_user_by_firm_id(conn, person.issuer, person.subject) if kept else None
        if owner is not None and owner.email != admin.email:
            return _test_failed(attempt, "That firm account is connected to another person here."), False
        if kept and owner is None and admin.firm_id is not None:
            return _test_failed(attempt, "Your account here is connected to another firm account. Test with that one."), False
        settings.save_passed(conn, attempt.service, person.issuer, admin.email)
        if owner is None:   # their own session here and the firm's word for the email: no password needed
            _connect(conn, admin.email, person.issuer, person.subject, attempt.address)
    _failed.pop(attempt.testing_email, None)
    response = _go(SETTINGS_PAGE)
    _take_key(response)
    return response, True
