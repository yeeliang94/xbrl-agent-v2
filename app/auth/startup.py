"""Start-up steps for login: the bootstrap admin and the refusals to start with
unsafe settings. Ported from v1 `server.py` (`_bootstrap_admin_from_env`,
`_check_auth_startup_config`)."""
from __future__ import annotations

import logging
import os
from typing import Optional

from app import db
from app.auth import config, passwords, store
from app.utils.address import bind_host, is_loopback
from app.utils.runtime import on_azure

logger = logging.getLogger(__name__)

MIN_SECRET_LEN = 32
# Who the audit log says made a bootstrap change: the machine's settings, not a person.
BOOTSTRAP_ACTOR = "start-up settings"


def is_bootstrap_email(email: str) -> bool:
    return store.normalize_email(email) == store.normalize_email(os.environ.get("BOOTSTRAP_ADMIN_EMAIL", ""))


def bootstrap_admin_from_env() -> Optional[str]:
    """Make sure someone can sign in as an admin, from BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD.

    Until an enabled admin has chosen their own password, each start issues this one again, so a first sign-in
    weeks after the deploy still works. After that only one thing is left for the settings to do: make a new
    admin for an email that has never had an account, the way back in for a sole admin who forgot their
    password. Accounts are never deleted, so settings left in place undo no later decision about a person.
    The password is a temporary one: anyone who can read the machine's settings knows it."""
    email = store.normalize_email(os.environ.get("BOOTSTRAP_ADMIN_EMAIL", ""))
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or not password:
        return None
    logger.warning("BOOTSTRAP_ADMIN_PASSWORD is still set. Delete it once the admin has chosen their own password.")
    with db.connect() as conn:
        if (why := _nothing_to_do(conn, email)) is not None:
            return why
    if (reason := passwords.refusal(password, email)) is not None:
        logger.warning("BOOTSTRAP_ADMIN_PASSWORD was not used, so no admin was created. %s", reason)
        return "skipped-password"
    name = os.environ.get("BOOTSTRAP_ADMIN_NAME", "").strip() or "Local Admin"
    password_hash = passwords.hash_password(password)
    with db.connect(immediate=True) as conn:
        return _bootstrap(conn, email, name, password_hash)


def _nothing_to_do(conn, email: str) -> Optional[str]:
    """Why a start leaves this email alone, or None when it acts on it."""
    user = store.fetch_user(conn, email)
    if user is None:
        return None
    unfinished = (user.is_admin and user.must_change_password
                  and store.temporary_password_from(conn, email) == BOOTSTRAP_ACTOR)
    if store.has_settled_admin(conn) and not unfinished:
        return "not-needed"
    if user.disabled:
        return "disabled"
    if not user.is_admin and any(u.is_admin and not u.disabled and u.password_hash for u in store.list_users(conn)):
        return "not-an-admin"   # someone made them a non-admin, and there is another admin to ask
    return None


def after_expiry(email: str) -> str:
    """What gets this person a new temporary password, in one sentence."""
    if is_bootstrap_email(email):
        with db.connect() as conn:
            acts = _nothing_to_do(conn, email) is None
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        if acts and not password:
            return "Set BOOTSTRAP_ADMIN_PASSWORD to a new one, then restart the app."
        if acts and passwords.refusal(password, email) is not None:
            return "BOOTSTRAP_ADMIN_PASSWORD does not meet the password rules, so change it, then restart the app."
        if acts:
            return "Restart the app to issue it again."
    return "Ask an admin for a new one."


def _bootstrap(conn, email: str, name: str, password_hash: str) -> str:
    if (why := _nothing_to_do(conn, email)) is not None:
        return why
    existing = store.fetch_user(conn, email)
    if existing is None:
        store.create_user(conn, email, name, password_hash, is_admin=True, must_change_password=True)
        store.add_audit(conn, BOOTSTRAP_ACTOR, "user_added", email, {"is_admin": True})
        return "created"
    if not existing.is_admin:
        store.set_admin(conn, email, True)
        store.add_audit(conn, BOOTSTRAP_ACTOR, "role_changed", email, {"is_admin": True})
    if not existing.must_change_password and existing.password_hash:
        return "promoted-existing"   # they already chose their own password: it stays
    store.set_password(conn, email, password_hash, must_change_password=True)
    store.add_audit(conn, BOOTSTRAP_ACTOR, "password_reset", email)
    return "password-issued-again"


def ensure_dev_user() -> None:
    """With AUTH_MODE=dev (never in production), everyone is signed in as the
    dev user, so that user needs a `users` row: runs and uploads point at it.
    It has no password, so it cannot sign in any other way."""
    if not config.dev_bypass_active():
        return
    from app.auth.middleware import DEV_USER

    with db.connect(immediate=True) as conn:
        conn.execute(
            "INSERT INTO users(email, name, password_hash, is_admin, created_at) VALUES (?, ?, NULL, 1, ?) "
            "ON CONFLICT(email) DO NOTHING", (DEV_USER.email, DEV_USER.name, db.now()))


def _refuse(sentence: str) -> None:
    logger.error("The app did not start: %s", sentence)
    raise RuntimeError(sentence)


def check_config() -> None:
    """Refuse to start with settings that would leave the app open. Raises
    RuntimeError, which stops FastAPI's start-up."""
    if on_azure():
        _check_production()
        return
    # HOST is what `python -m app.main` listens on. A server started by uvicorn directly names its own, so
    # in dev mode the gate also looks at where each request arrived (`middleware._from_this_machine`).
    if is_loopback(bind_host()):
        return
    if config.dev_mode_enabled():
        _refuse("AUTH_MODE=dev signs everyone in as an admin, so HOST must be blank or 127.0.0.1.")
    logger.warning("HOST=%s lets other computers reach this app without encryption, so passwords and client "
                   "figures can be read on the network. Leave HOST blank unless you mean to.", bind_host())


def _check_production() -> None:
    if config.dev_mode_enabled():
        _refuse("AUTH_MODE=dev is set in production. Remove it: production always needs a real sign-in.")
    secret = os.environ.get("SESSION_SECRET", "")
    if not secret:
        _refuse("SESSION_SECRET is not set in production. Set it to a long random value before starting.")
    if len(secret) < MIN_SECRET_LEN:
        _refuse(f"SESSION_SECRET is too short. Set it to a random value of at least {MIN_SECRET_LEN} characters.")
    with db.connect() as conn:
        if store.count_users(conn, enabled_only=True) == 0:
            _refuse("No enabled account exists. Set BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD "
                    "for the first start.")
