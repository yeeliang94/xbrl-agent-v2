"""Passwords, sessions and who asked: what a stolen session, an old message or another website cannot do."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import db
from app.auth import lockout, passwords, startup, store
from tests.conftest import PASSWORD, login, make_user

ANA, BOSS = "ana@firm.com", "boss@firm.com"
NEW = "maple-orbit-4821"


@pytest.fixture
def app_that_answers_errors(client):
    return TestClient(client.app, raise_server_exceptions=False)


@pytest.fixture
def boss(client):
    make_user(BOSS, is_admin=True, name="Boss")
    assert login(client, BOSS).status_code == 200
    return client


def _ago(**age) -> str:
    return (datetime.now(timezone.utc) - timedelta(**age)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _run_sql(sql: str, *values) -> None:
    with db.connect() as conn:
        conn.execute(sql, values)


def _audit(group: str) -> list[tuple]:
    with db.connect() as conn:
        return [(e["action"], e["actor_email"], e["target"], e["detail"]) for e in store.list_audit(conn, group=group)]


def _change(client, new: str, current: str = PASSWORD):
    return client.post("/api/auth/change-password", json={"current_password": current, "new_password": new})


# The write lock ---------------------------------------------------------------

def test_no_password_is_checked_or_hashed_while_the_database_is_held(boss, monkeypatch):
    """A slow check inside a write transaction held up every save in the app."""
    checks = []

    def free_to_write(real):
        def checked(*args):
            other = sqlite3.connect(db.db_path(), timeout=0)
            other.execute("BEGIN IMMEDIATE")   # raises when the caller holds the write lock
            other.close()
            checks.append(real.__name__)
            return real(*args)
        return checked

    monkeypatch.setattr(passwords, "hash_password", free_to_write(passwords.hash_password))
    monkeypatch.setattr(passwords, "verify_password", free_to_write(passwords.verify_password))
    assert boss.post("/api/admin/users", json={"email": ANA}).status_code == 200
    assert boss.post(f"/api/admin/users/{ANA}/reset-password").status_code == 200
    assert _change(boss, NEW).status_code == 204
    assert login(boss, BOSS, NEW).status_code == 200
    assert login(boss, "nobody@firm.com").status_code == 401
    assert len(checks) == 6


def test_a_password_reset_during_the_check_refuses_the_sign_in(client, monkeypatch):
    make_user(ANA)
    real = passwords.verify_password

    def reset_meanwhile(password_hash, password):
        right = real(password_hash, password)
        _run_sql("UPDATE users SET password_hash = 'another' WHERE email = ?", ANA)
        return right

    monkeypatch.setattr(passwords, "verify_password", reset_meanwhile)
    assert login(client, ANA).status_code == 401


def test_signing_out_while_a_new_password_is_being_checked_is_not_undone(client, monkeypatch):
    make_user(ANA)
    login(client, ANA)
    real = passwords.hash_password

    def signed_out_meanwhile(password):
        _run_sql("DELETE FROM sessions WHERE email = ?", ANA)
        return real(password)

    monkeypatch.setattr(passwords, "hash_password", signed_out_meanwhile)
    changed = client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "maple-orbit-4821"})
    assert changed.status_code == 401 and client.get("/api/auth/me").status_code == 401
    assert login(client, ANA).status_code == 200   # the old password still stands


def test_when_too_many_passwords_are_being_checked_the_rest_are_told_to_wait(client, monkeypatch):
    make_user(ANA)
    monkeypatch.setattr(passwords, "_WAIT_SECONDS", 0.01)
    for _ in range(passwords._AT_ONCE):
        passwords._running.acquire()
    try:
        answers = [login(client, ANA) for _ in range(8)]
    finally:
        for _ in range(passwords._AT_ONCE):
            passwords._running.release()
    assert {a.status_code for a in answers} == {429}
    assert "Try again in a moment" in answers[0].json()["detail"]
    assert login(client, ANA).status_code == 200   # none of them counted as a guess


def test_one_address_cannot_fill_the_line_for_passwords(client):
    make_user(ANA)
    here = [lockout.place("testclient") for _ in range(lockout.PLACES_EACH)]
    for held in here:
        held.__enter__()
    try:
        assert login(client, ANA).status_code == 429
        with lockout.place("10.0.0.2"):   # someone elsewhere still gets in
            pass
    finally:
        for held in here:
            held.__exit__(None, None, None)
    assert 2 * lockout.PLACES_EACH < passwords._AT_ONCE + passwords._IN_LINE
    assert login(client, ANA).status_code == 200   # places are given back, and none counted as a guess
    assert not lockout._in_place


def test_an_error_while_signing_in_is_not_a_wrong_password(app_that_answers_errors, monkeypatch):
    client = app_that_answers_errors
    make_user(ANA)

    def locked(*_args):
        raise sqlite3.OperationalError("database is locked")

    for broken in ((store, "fetch_user"), (passwords, "verify_password"), (store, "record_sign_in")):
        with monkeypatch.context() as patch:
            patch.setattr(*broken, locked)
            assert [login(client, ANA).status_code for _ in range(6)] == [500] * 6
    assert login(client, ANA).status_code == 200
    with monkeypatch.context() as patch:
        patch.setattr(passwords, "verify_password", locked)
        assert [_change(client, NEW).status_code for _ in range(6)] == [500] * 6
    assert _change(client, NEW).status_code == 204


def test_a_wrong_password_counts_even_when_its_lockout_cannot_be_recorded(app_that_answers_errors, monkeypatch):
    from app.auth import routes

    make_user(ANA)

    def locked(*_args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(routes, "_audit_lockout", locked)
    codes = [login(app_that_answers_errors, ANA, f"guess-{n}").status_code for n in range(6)]
    assert codes == [401] * 4 + [500, 429]


# New passwords ----------------------------------------------------------------

@pytest.mark.parametrize("password, sentence", [
    ("elevenchars", "at least 12 characters"),
    ("x7" * 129, "at most 256 characters"),
    ("            ", "repeats one character"),
    ("Password2026!", "too common"),
    ("P@ssw0rd123456", "too common"),
    ("@dmin1234567", "too common"),
    ("2026!@dmin!2026", "too common"),
    ("w3lc0m3123456", "too common"),
    ("123456789012", "too common"),
    ("odell-orbit-48", "contains your email name"),
    ("maple\ud800orbit-4821", "cannot be used"),
])
def test_a_weak_password_is_refused_in_one_sentence(password, sentence):
    assert sentence in passwords.refusal(password, "odell@firm.com")


@pytest.mark.parametrize("password", [NEW, PASSWORD, "banana tree house", "840193756102", passwords.generate_temporary_password()])
def test_a_reasonable_password_is_accepted(password):
    assert passwords.refusal(password, ANA) is None


def test_a_password_from_before_the_rules_still_signs_in(client):
    make_user(ANA, password="password")
    assert login(client, ANA, "password").status_code == 200
    assert _change(client, "short", "password").status_code == 422


@pytest.mark.parametrize("field", ["email", "password"])
def test_text_that_cannot_be_encoded_is_refused_not_an_error(client, field):
    make_user(ANA)
    body = {"email": f'"{ANA}"', "password": '"x"'} | {field: '"\\ud800"'}
    answer = client.post("/api/auth/login/password", headers={"Content-Type": "application/json"},
                         content=f'{{"email": {body["email"]}, "password": {body["password"]}}}')
    assert answer.status_code in (401, 422) and isinstance(answer.json()["detail"], str)


def test_guessing_the_current_password_is_locked_out(client):
    make_user(ANA)
    login(client, ANA)
    assert [_change(client, NEW, f"guess-{n}").status_code for n in range(7)] == [403] * 5 + [429] * 2
    assert _change(client, NEW).status_code == 429
    assert _audit("users") == [("password_check_locked", ANA, ANA, None)]


# Sessions ---------------------------------------------------------------------

def test_changing_a_password_signs_everyone_else_out(client):
    make_user(ANA)
    other = TestClient(client.app)
    assert login(other, ANA).status_code == login(client, ANA).status_code == 200
    before = client.cookies.get("xbrl_session")
    assert _change(client, NEW).status_code == 204
    assert other.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 200 and client.cookies.get("xbrl_session") != before


def test_a_session_ends_after_seven_days_however_active(client):
    make_user(ANA)
    login(client, ANA)
    _run_sql("UPDATE sessions SET created_at = ?", _ago(days=6, hours=23))
    assert client.get("/api/auth/me").status_code == 200
    _run_sql("UPDATE sessions SET created_at = ?", _ago(days=7, minutes=1))
    assert client.get("/api/auth/me").status_code == 401


def test_a_sign_in_clears_sessions_that_have_run_out(client):
    make_user(ANA)
    with db.connect() as conn:
        for name, created, seen in (("idle", _ago(hours=5), _ago(hours=2)), ("old", _ago(days=8), _ago(minutes=1)),
                                    ("live", _ago(hours=5), _ago(minutes=1))):
            conn.execute("INSERT INTO sessions(id, email, created_at, last_seen_at) VALUES (?, ?, ?, ?)",
                         (name, ANA, created, seen))
    login(client, ANA)
    with db.connect() as conn:
        kept = {r["id"] for r in conn.execute("SELECT id FROM sessions")}
    assert "live" in kept and len(kept) == 2


def test_a_cookie_with_other_letters_is_only_not_signed_in(client):
    answer = client.get("/api/auth/me", headers={"Cookie": "xbrl_session=caf\xe9.\xe9".encode("latin-1")})
    assert answer.status_code == 401


def test_a_temporary_password_stops_working_after_72_hours(client, monkeypatch):
    make_user(ANA, must_change_password=True)
    _run_sql("UPDATE users SET password_set_at = ?", _ago(hours=73))
    wrong = login(client, ANA, "not-the-password")
    assert wrong.status_code == 401 and "expired" not in wrong.text   # only who knows it is told
    right = login(client, ANA)
    assert right.status_code == 403
    assert right.json()["detail"] == "This temporary password has expired. Ask an admin for a new one."
    _run_sql("UPDATE users SET password_set_at = ?", _ago(hours=71))
    assert login(client, ANA).status_code == 200


def test_a_first_sign_in_a_week_after_the_deploy_works_after_a_restart(client, monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", BOSS)
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", NEW)
    startup.bootstrap_admin_from_env()
    _run_sql("UPDATE users SET password_set_at = ?", _ago(days=7))
    assert "Restart the app" in login(client, BOSS, NEW).json()["detail"]
    startup.bootstrap_admin_from_env()
    assert login(client, BOSS, NEW).json()["user"]["must_change_password"] is True


def _start_with(monkeypatch, email: str, password: str):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", email)
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", password)
    return startup.bootstrap_admin_from_env()


def test_a_sole_admin_who_forgot_the_password_gets_back_in_with_a_new_email(client, monkeypatch):
    make_user(BOSS, is_admin=True)
    assert _start_with(monkeypatch, "boss2@firm.com", NEW) == "created"
    assert _audit("users") == [("user_added", startup.BOOTSTRAP_ACTOR, "boss2@firm.com", {"is_admin": True})]
    _run_sql("UPDATE users SET password_set_at = ? WHERE email = 'boss2@firm.com'", _ago(days=4))
    assert "Restart the app" in login(client, "boss2@firm.com", NEW).json()["detail"]
    assert startup.bootstrap_admin_from_env() == "password-issued-again"   # and a restart does issue it
    assert login(client, "boss2@firm.com", NEW).json()["user"]["is_admin"] is True
    assert _change(client, "cedar-lantern-77").status_code == 204
    assert startup.bootstrap_admin_from_env() == "not-needed"
    assert login(client, "boss2@firm.com", "cedar-lantern-77").status_code == 200


def test_a_new_start_up_password_puts_out_whoever_used_the_old_one(client, monkeypatch):
    assert _start_with(monkeypatch, BOSS, NEW) == "created"
    assert login(client, BOSS, NEW).status_code == 200
    assert _start_with(monkeypatch, BOSS, "cedar-lantern-77") == "password-issued-again"
    assert _change(client, "harbour-violet-31").status_code == 401


@pytest.mark.parametrize("change", ["", "disabled = 1", "is_admin = 0", "must_change_password = 1"])
def test_settings_left_in_place_change_no_account_that_exists(monkeypatch, change):
    make_user(BOSS, is_admin=True)
    make_user(ANA, is_admin=True)
    if change:
        _run_sql(f"UPDATE users SET {change} WHERE email = ?", ANA)
    with db.connect() as conn:
        before = store.fetch_user(conn, ANA)
    assert _start_with(monkeypatch, ANA, NEW) == "not-needed"
    with db.connect() as conn:
        assert store.fetch_user(conn, ANA) == before
    assert _audit("users") == []


def test_a_recovery_account_someone_disabled_stays_disabled(monkeypatch):
    make_user(BOSS, is_admin=True)
    assert _start_with(monkeypatch, ANA, NEW) == "created"
    _run_sql("UPDATE users SET disabled = 1 WHERE email = ?", ANA)
    assert startup.bootstrap_admin_from_env() == "disabled"


@pytest.mark.parametrize("setting, sentence", [
    (NEW, "Restart the app to issue it again."),
    ("", "Set BOOTSTRAP_ADMIN_PASSWORD to a new one, then restart the app."),
    ("short", "BOOTSTRAP_ADMIN_PASSWORD does not meet the password rules, so change it, then restart the app."),
])
def test_an_expired_first_password_says_what_really_gets_a_new_one(client, monkeypatch, setting, sentence):
    _start_with(monkeypatch, BOSS, NEW)
    _run_sql("UPDATE users SET password_set_at = ?", _ago(days=7))
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", setting)
    assert login(client, BOSS, NEW).json()["detail"] == f"This temporary password has expired. {sentence}"


def test_a_password_an_admin_issued_is_not_promised_by_a_restart(client, monkeypatch):
    make_user(BOSS, is_admin=True)
    make_user(ANA, is_admin=True, must_change_password=True)
    assert _start_with(monkeypatch, ANA, NEW) == "not-needed"
    _run_sql("UPDATE users SET password_set_at = ? WHERE email = ?", _ago(days=7), ANA)
    assert login(client, ANA).json()["detail"].endswith("Ask an admin for a new one.")


# Who asked --------------------------------------------------------------------

@pytest.mark.parametrize("site, status", [("cross-site", 403), ("same-site", 403), ("same-origin", 204), (None, 204)])
def test_another_website_cannot_change_anything(client, site, status):
    make_user(ANA)
    login(client, ANA)
    headers = {"Sec-Fetch-Site": site} if site else {}
    assert client.get("/api/auth/me", headers=headers).status_code == 200   # following a link here is fine
    assert client.post("/api/auth/logout", headers=headers).status_code == status


def test_dev_sign_in_answers_this_computer_only(monkeypatch):
    from app.main import create_app

    monkeypatch.setenv("AUTH_MODE", "dev")
    app = create_app(start_worker=False)
    with TestClient(app, base_url="http://localhost:5174") as here:   # the page's own port, through Vite
        assert here.get("/api/admin/users").status_code == 200
        assert here.get("/api/admin/users", headers={"Host": "evil.example"}).status_code == 403
        assert here.post("/api/auth/logout", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    network = TestClient(app, base_url="http://192.168.1.20:8100")
    assert network.get("/api/admin/users", headers={"Host": "localhost"}).status_code == 403


def test_dev_sign_in_refuses_a_request_that_does_not_say_where_it_arrived():
    from starlette.requests import Request

    from app.auth.middleware import _from_this_machine

    scope = {"type": "http", "headers": [(b"host", b"localhost:8100")]}
    assert _from_this_machine(Request(scope | {"server": ("127.0.0.1", 8100)}))
    assert not _from_this_machine(Request(scope))
    assert not _from_this_machine(Request(scope | {"server": None}))


def test_dev_sign_in_does_not_start_on_the_network(monkeypatch, caplog):
    monkeypatch.setenv("HOST", "0.0.0.0")
    startup.check_config()   # allowed, with a warning
    assert "lets other computers reach this app" in caplog.text
    monkeypatch.setenv("AUTH_MODE", "dev")
    with pytest.raises(RuntimeError, match="HOST"):
        startup.check_config()
    monkeypatch.setenv("HOST", "")   # as .env.example leaves it
    startup.check_config()


def test_blank_host_and_port_mean_this_computer_on_8100(monkeypatch):
    from app.utils.address import bind_host, bind_port

    monkeypatch.setenv("HOST", "")
    monkeypatch.setenv("PORT", "")
    assert (bind_host(), bind_port()) == ("127.0.0.1", 8100)


# What is recorded -------------------------------------------------------------

def test_sign_ins_sign_outs_and_one_row_per_lockout_are_audited(client, caplog):
    make_user(ANA)
    login(client, ANA)
    client.post("/api/auth/logout")
    for n in range(9):
        login(client, ANA, f"guess-{n}")
        login(client, "nobody@firm.com", f"guess-{n}")   # no account: never in the audit log
    at = {"address": "testclient"}
    assert _audit("sign_ins") == [("sign_in_locked", ANA, ANA, at), ("sign_out", ANA, ANA, at),
                                  ("sign_in", ANA, ANA, {**at, "method": "password"})]
    assert "Failed sign-in for an…@firm.com from testclient." in caplog.text and "guess-" not in caplog.text


def test_downloads_of_records_are_audited(boss):
    from tests.conftest import make_run

    run_id = make_run()
    for path in (f"/api/runs/{run_id}/traces", "/api/settings/records/logs", "/api/settings/records/usage"):
        assert boss.get(path).status_code == 200
    assert _audit("runs") == [("run_traces_downloaded", BOSS, f"Run {run_id}", None)]
    assert [row[0] for row in _audit("settings")] == ["records_usage_downloaded", "records_logs_downloaded"]


def test_only_an_admin_sees_what_is_deployed(boss, monkeypatch):
    from app import main

    monkeypatch.setattr(main, "_deployed_commit", lambda: "abc1234")
    monkeypatch.setattr(main.copies, "status", lambda: {"saving": True})
    assert boss.get("/api/admin/status").json() == {
        "version": main.VERSION, "commit": "abc1234", "database_copy": {"saving": True}}
    assert boss.get("/api/health").json() == {"status": "ok", "version": main.VERSION}
    make_user(ANA)
    login(boss, ANA)
    assert boss.get("/api/admin/status").status_code == 403


@pytest.mark.parametrize("email", ["a\nb@firm.com", "<img/src=x>@firm.com", "a b@firm.com", "a@firm.com\x00", "a@", "é@firm.com"])
def test_a_new_users_email_is_plain_characters(boss, email):
    assert boss.post("/api/admin/users", json={"email": email}).status_code == 422
