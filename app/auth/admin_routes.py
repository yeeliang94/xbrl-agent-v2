"""Admin user management and the audit log. Route names follow v1
`auth/routes.py`. Every route checks the admin role on the server."""
from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import db
from app.auth import passwords, sessions, store
from app.auth.deps import require_admin
from app.auth.sso import settings as firm_account

router = APIRouter(prefix="/api/admin")


# Plain characters only: the email is shown on Settings, kept in the log and used in web addresses.
_EMAIL = re.compile(r"[A-Za-z0-9.!$&'*+=^_{|}~-]+@[A-Za-z0-9.-]+")


class AddUserBody(BaseModel):
    email: str
    name: str = ""
    is_admin: bool = False


class SetAdminBody(BaseModel):
    is_admin: bool


def _error(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


def _last_admin_refusal(conn, email: str) -> Optional[JSONResponse]:
    """The refusal when losing this account would leave no enabled admin, else None."""
    user = store.fetch_user(conn, email)
    if user is None or not user.is_admin or user.disabled:
        return None
    if store.count_enabled_admins(conn) <= 1:
        return _error(409, f"{user.name or user.email} is the only admin. Make someone else an admin first.")
    return _last_password_refusal(conn, user)


def _last_password_refusal(conn, user: store.User) -> Optional[JSONResponse]:
    """The refusal when losing this account would leave no admin with a password that works, else None. With firm
    account log in on it must be one they chose: the way in when the firm's service is down."""
    if firm_account.is_on(conn):
        return _last_own_password_refusal(conn, user)
    others = (u for u in store.list_users(conn) if u.is_admin and not u.disabled and u.email != user.email)
    if not user.has_password or any(u.has_password and not sessions.temporary_password_ran_out(u) for u in others):
        return None
    return _error(409, f"{user.name or user.email} is the only admin with a password that works. Set one for another "
                       "admin first.")


def _last_own_password_refusal(conn, user: store.User) -> Optional[JSONResponse]:
    """The refusal when no other admin has a password they chose, else None."""
    if store.has_settled_admin(conn, besides=user.email) or not store.has_settled_admin(conn):
        return None   # someone else has one, or there is none to lose
    return _error(409, f"{user.name or user.email} is the only admin with their own password. Another admin must "
                       "set one first.")


@router.get("/users")
def list_users(admin: store.User = Depends(require_admin)):
    with db.connect() as conn:
        return {"users": [u.admin_view() for u in store.list_users(conn)]}


@router.post("/users")
def add_user(body: AddUserBody, admin: store.User = Depends(require_admin)):
    """Create an account with a one-time temporary password, returned once. With firm account log in on it has
    none: the person logs in with the firm account."""
    email = store.normalize_email(body.email)
    if len(email) > 254 or not _EMAIL.fullmatch(email):
        return _error(422, "Enter a valid email.")
    temporary = passwords.generate_temporary_password()
    password_hash = passwords.hash_password(temporary)
    with db.connect(immediate=True) as conn:
        firm = firm_account.read(conn)
        if firm.on and not firm.service.allows(email):
            return _error(422, f"Use an email at {' or '.join(firm.service.email_domains)}. No other can log in.")
        if firm.on:
            temporary = password_hash = None
        created = store.create_user(
            conn, email, " ".join(body.name.split()), password_hash,
            is_admin=body.is_admin, must_change_password=not firm.on,
        )
        if not created:
            return _error(409, "An account with this email already exists.")
        store.add_audit(conn, admin.email, "user_added", email, {"is_admin": body.is_admin})
        user = store.fetch_user(conn, email)
    return {"user": user.admin_view(), "temporary_password": temporary}


@router.post("/users/{email}/disable")
def disable_user(email: str, admin: store.User = Depends(require_admin)):
    with db.connect(immediate=True) as conn:
        if (refusal := _last_admin_refusal(conn, email)) is not None:
            return refusal
        if not store.set_disabled(conn, email, True):
            return _error(404, "No account has this email.")
        store.add_audit(conn, admin.email, "user_disabled", store.normalize_email(email))
        return {"ok": True, "user": store.fetch_user(conn, email).admin_view()}


@router.post("/users/{email}/enable")
def enable_user(email: str, admin: store.User = Depends(require_admin)):
    with db.connect(immediate=True) as conn:
        if not store.set_disabled(conn, email, False):
            return _error(404, "No account has this email.")
        store.add_audit(conn, admin.email, "user_enabled", store.normalize_email(email))
        return {"ok": True, "user": store.fetch_user(conn, email).admin_view()}


@router.post("/users/{email}/reset-password")
def reset_password(email: str, admin: store.User = Depends(require_admin)):
    """Issue a new temporary password. The person is signed out everywhere."""
    temporary = passwords.generate_temporary_password()
    password_hash = passwords.hash_password(temporary)
    with db.connect(immediate=True) as conn:
        user = store.fetch_user(conn, email)
        if user is None:
            return _error(404, "No account has this email.")
        if user.email == admin.email:
            return _error(409, "Change your own password from your account instead.")
        if not firm_account.may_use_password(conn, user):
            return _error(409, f"{user.name or user.email} logs in with the firm account, so there is no password to "
                               "reset.")
        # On or off: an admin who came in with the firm account may have no password, and a reset one can run out.
        if user.is_admin and not user.disabled and (refusal := _last_own_password_refusal(conn, user)) is not None:
            return refusal
        store.set_password(conn, user.email, password_hash, must_change_password=True)
        store.add_audit(conn, admin.email, "password_reset", user.email)
        user = store.fetch_user(conn, user.email)
    return {"user": user.admin_view(), "temporary_password": temporary}


@router.post("/users/{email}/admin")
def set_admin(email: str, body: SetAdminBody, admin: store.User = Depends(require_admin)):
    with db.connect(immediate=True) as conn:
        if not body.is_admin and (refusal := _last_admin_refusal(conn, email)) is not None:
            return refusal
        if not store.set_admin(conn, email, body.is_admin):
            return _error(404, "No account has this email.")
        store.add_audit(
            conn, admin.email, "role_changed", store.normalize_email(email),
            {"is_admin": body.is_admin},
        )
        user = store.fetch_user(conn, email)
    return {"user": user.admin_view()}


@router.get("/audit")
def audit_log(
    before: Optional[int] = None, limit: int = 50, offset: int = 0, actor: Optional[str] = None,
    group: Optional[str] = None, admin: store.User = Depends(require_admin),
):
    """Newest first. `actor` is a person's email; `group` is one of `store.AUDIT_GROUPS`."""
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    with db.connect() as conn:
        events = store.list_audit(conn, limit=limit, before_id=before, offset=offset, actor=actor, group=group)
        total = store.count_audit(conn, actor=actor, group=group)
        people = store.audit_people(conn)
    more = len(events) == limit if before is not None else offset + len(events) < total
    return {"events": events, "has_more": more, "total": total, "people": people}
