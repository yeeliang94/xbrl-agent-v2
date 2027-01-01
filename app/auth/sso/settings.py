"""The firm account settings: where the firm's sign-in service is and whether people log in with it.

Kept in one row of the `settings` table, apart from `app/settings/store.py`: only an admin may read them, and
they are saved only by a log in that worked with them (`routes.py`), never by a plain save. The client secret
is in `.env`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
from dataclasses import asdict, dataclass, replace
from typing import Any, Optional
from urllib.parse import urlsplit

from app import db
from app.auth import store
from app.utils.address import is_loopback

logger = logging.getLogger(__name__)

SECRET_NAME = "FIRM_ACCOUNT_CLIENT_SECRET"
CALLBACK_PATH = "/api/auth/sso/callback"
DISCOVERY_PATH = "/.well-known/openid-configuration"
_ROW = "firm_account"
_DOMAIN = re.compile(r"(?=.{1,253}$)[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63})+")
_CLIENT_ID = re.compile(r"[\x21-\x7e]{1,255}")
LABELS = {"app_address": "App address", "service_address": "Service address", "client_id": "Client ID",
          "email_domains": "Email domains"}


class Refused(ValueError):
    """Settings that cannot be used. The message is one plain sentence; `field` is the one it is about."""

    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Service:
    """One set of settings, checked."""
    app_address: str
    service_address: str
    client_id: str
    email_domains: tuple[str, ...]

    @property
    def return_address(self) -> str:
        return self.app_address + CALLBACK_PATH

    def allows(self, email: str) -> bool:
        name, _, domain = store.normalize_email(email).rpartition("@")
        return bool(name) and domain in self.email_domains

    def as_fields(self) -> dict[str, str]:
        """As the Settings page shows them."""
        return {**asdict(self), "email_domains": ", ".join(self.email_domains)}


@dataclass(frozen=True)
class Saved:
    service: Optional[Service] = None
    issuer: str = ""          # what the service called itself when these settings passed
    on: bool = False
    tested_at: Optional[str] = None
    secret_mark: str = ""     # tells whether the client secret is still the one that passed (`_mark`)


def secret() -> str:
    return os.environ.get(SECRET_NAME, "").strip()


def _mark(salt: str) -> str:
    """A salted hash of the client secret: enough to see that it changed, and no way back to it."""
    return salt + ":" + hashlib.sha256(f"{salt}:{secret()}".encode()).hexdigest()


def expect_secret() -> None:
    if not secret():
        raise Refused(f"Put {SECRET_NAME} in .env, then restart the app.")


def is_secure(address: str) -> bool:
    """An https address with a host, no sign-in details and no fragment."""
    try:
        parts = urlsplit(address)
        parts.port   # raises for a port that is no number
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc and not parts.fragment


def _app_address(value: str) -> str:
    address = value.rstrip("/")
    try:
        parts = urlsplit(address)
        host, _ = parts.hostname or "", parts.port
    except ValueError:
        host, parts = "", urlsplit("")
    local = parts.scheme == "http" and is_loopback(host)
    if not (is_secure(address) or local) or parts.path or parts.query or "@" in parts.netloc:
        raise Refused("Enter the address people open the app at, starting with https:// and with nothing after the "
                      "name.", "app_address")
    return address


def check(fields: dict[str, Any]) -> Service:
    """The settings as a `Service`, or `Refused` naming the first field that cannot be used."""
    values = {name: str(fields.get(name) or "").strip() for name in LABELS}
    for name, value in values.items():
        if not value:
            raise Refused(f"Fill in {LABELS[name]}.", name)
    address = values["service_address"]
    if len(address) > 500 or not is_secure(address) or not address.endswith(DISCOVERY_PATH):
        raise Refused(f"Enter the service's https address that ends in {DISCOVERY_PATH}.", "service_address")
    if not _CLIENT_ID.fullmatch(values["client_id"]):
        raise Refused("Enter the client ID as IT gave it, with no spaces.", "client_id")
    domains = tuple(dict.fromkeys(d.strip().lower().lstrip("@") for d in values["email_domains"].split(",") if d.strip()))
    if not domains or len(domains) > 50 or not all(_DOMAIN.fullmatch(d) for d in domains):
        raise Refused("Enter email domains such as firm.com, with a comma between them.", "email_domains")
    return Service(_app_address(values["app_address"]), address, values["client_id"], domains)


def read(conn: sqlite3.Connection) -> Saved:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (_ROW,)).fetchone()
    if row is None:
        return Saved()
    try:
        kept = json.loads(row["value_json"])
        fields = kept["service"]
        service = Service(fields["app_address"], fields["service_address"], fields["client_id"],
                          tuple(fields["email_domains"]))
        return Saved(service, str(kept["issuer"]), kept["on"] is True, kept.get("tested_at"),
                     str(kept.get("secret_mark") or ""))
    except (ValueError, KeyError, TypeError):
        logger.warning("The saved firm account settings cannot be read, so firm account log in is off.")
        return Saved()


def is_on(conn: sqlite3.Connection) -> bool:
    return read(conn).on


def may_use_password(conn: sqlite3.Connection, user: store.User) -> bool:
    """While people log in with the firm account, a password is only an admin's way in when that is down."""
    return user.is_admin or not is_on(conn)


def knows_people_by(saved: Saved, service: Service, issuer: str) -> bool:
    """True when the ids kept for people are still the ones this service would give. Another service has its own,
    and some (Microsoft is one) give each client ID its own too."""
    return saved.service is not None and saved.issuer == issuer and saved.service.client_id == service.client_id


def _write(conn: sqlite3.Connection, saved: Saved, actor: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value_json, updated_at, updated_by) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at, "
        "updated_by = excluded.updated_by", (_ROW, json.dumps(asdict(saved)), db.now(), actor))


def _audit(conn: sqlite3.Connection, actor: str, name: str, label: str, before: str, after: str) -> None:
    if before != after:
        store.add_audit(conn, actor, "setting_changed", f"{_ROW}.{name}",
                        {"setting": label, "from": before or "not set", "to": after})


def save_passed(conn: sqlite3.Connection, service: Service, issuer: str, actor: str) -> None:
    """Keep settings that a log in just worked with. When the service now knows people by other ids, the ones
    kept are cleared: they would match nobody, and refuse the very people they stand for."""
    before = read(conn)
    if before.service is not None and not knows_people_by(before, service, issuer):
        store.clear_firm_ids(conn)
    old = before.service.as_fields() if before.service else {}
    for name, value in service.as_fields().items():
        _audit(conn, actor, name, LABELS[name], old.get(name, ""), value)
    _write(conn, Saved(service, issuer, before.on, db.now(), _mark(secrets.token_hex(16))), actor)


def switch(conn: sqlite3.Connection, on: bool, actor: str) -> None:
    """Turn firm account log in on or off. `Refused` when turning it on could leave nobody able to get in."""
    saved = read(conn)
    if on == saved.on:
        return
    if on and saved.service is None:
        raise Refused("Test and save the settings first.")
    if on:
        expect_secret()
        if not hmac.compare_digest(saved.secret_mark, _mark(saved.secret_mark.partition(":")[0])):
            raise Refused("The client secret has changed since the last test. Test and save again.")
    if on and not store.has_settled_admin(conn):
        raise Refused("One admin needs a password of their own first.")
    _audit(conn, actor, "on", "Log in with firm account", "on" if saved.on else "off", "on" if on else "off")
    _write(conn, replace(saved, on=on), actor)
