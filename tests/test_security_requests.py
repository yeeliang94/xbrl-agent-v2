"""What a request may send, and the plain answer to one the app cannot use."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import stat
import time

import pytest

from app import body_limit, db, uploads
from app.records import server_log
from app.utils.masking import mask
from app.utils.paths import output_dir
from tests.conftest import every_route, login, make_user

LOGIN = "/api/auth/login/password"


@pytest.fixture
def boss(client):
    make_user("boss@firm.com", is_admin=True)
    assert login(client, "boss@firm.com").status_code == 200
    return client


async def _call(app, path: str, pieces, *, method: str = "POST", headers=()) -> tuple[int, dict, bytes]:
    """One request sent piece by piece, as a slow or streaming sender would."""
    waiting = iter(pieces)
    sent = []

    async def receive():
        piece = next(waiting, None)
        if piece is None:
            await asyncio.sleep(3600)
        return piece

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
             "scheme": "http", "http_version": "1.1", "root_path": "", "client": ("127.0.0.1", 1),
             "server": ("127.0.0.1", 8100), "headers": [(b"host", b"localhost"), (b"content-type", b"application/json"),
                                                        (b"transfer-encoding", b"chunked"), *headers]}
    await app(scope, receive, send)
    start = sent[0]
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, b"".join(
        m.get("body", b"") for m in sent[1:])


def _piece(size: int, more: bool = True) -> dict:
    return {"type": "http.request", "body": b"x" * size, "more_body": more}


# Size and time ----------------------------------------------------------------

def test_a_body_that_says_it_is_too_large_is_refused(client):
    answer = client.post(LOGIN, json={"email": "a@b.com", "password": "p" * 20_000})
    assert answer.status_code == 413 and answer.json() == {"detail": "This request is too large."}
    assert "content-security-policy" in answer.headers
    assert client.post("/nothing", content=b"x" * 20_000).status_code == 413


async def test_a_body_that_does_not_say_its_size_is_counted_as_it_arrives(client):
    endless = (_piece(8 * 1024) for _ in range(10_000))
    status, headers, body = await _call(client.app, LOGIN, endless)
    assert status == 413 and json.loads(body)["detail"] == "This request is too large."
    assert "x-content-type-options" in headers
    assert next(endless)   # it stopped reading


async def test_a_body_that_stops_part_way_is_given_up(client, monkeypatch):
    monkeypatch.setattr(body_limit, "_IDLE_SECONDS", 0.05)
    status, headers, body = await asyncio.wait_for(_call(client.app, LOGIN, [_piece(1)]), 5)
    assert status == 408 and headers["connection"] == "close"
    assert "took too long" in json.loads(body)["detail"]


def test_each_route_has_a_limit_that_fits_it(client):
    from app.settings import store

    store.update({"limits": {"document_upload_mb": 10, "workbook_upload_mb": 5}}, "boss@firm.com")
    size = lambda method, path: asyncio.run(body_limit.limit_for(method, path)).size // body_limit.KB
    assert size("POST", "/api/runs") == 11 * 1024
    assert {size("POST", f"/api/runs/7/{name}") for name in ("filled-workbook", "starting-workbook", "fills")} == {6 * 1024}
    assert size("POST", "/api/issues") == 11 * 1024
    assert size("POST", "/api/runs/7/setup") == size("PUT", "/api/settings") == 2 * 1024
    assert size("POST", LOGIN) == size("POST", "/anything") == 16


def test_every_route_that_takes_a_file_has_a_file_limit(client):
    """A new upload route must be added to the table in app/uploads.py, or it gets the small limit."""
    takes_file = [r for r in every_route(client.app)
                  if any("UploadFile" in str(f.field_info.annotation) for f in r.route.dependant.body_params)]
    assert len(takes_file) >= 5
    for route in takes_file:
        path = re.sub(r"\{[^}]*\}", "7", route.path)
        assert all(uploads.kind_for(method, path) for method in route.methods), route.path


def test_a_form_is_read_as_utf_8_whatever_encoding_the_sender_names(boss):
    """Some encodings take minutes to read a few hundred KB, and everyone waits."""
    body = '--X\r\nContent-Disposition: form-data; name="text"\r\n\r\nCafé\r\n--X--\r\n'.encode()
    answer = boss.post("/api/issues", content=body, headers={"Content-Type": "multipart/form-data; boundary=X; charset=punycode"})
    assert answer.status_code == 200 and answer.json()["issue"]["text"] == "Café"


def test_an_upload_over_the_settings_limit_is_refused_by_name_of_the_limit(boss):
    from app.settings import store

    store.update({"limits": {"document_upload_mb": 10}}, "boss@firm.com")
    answer = boss.post("/api/runs", files={"file": ("a.pdf", b"x" * (12 * 1024 * 1024), "application/pdf")})
    assert answer.status_code == 413 and answer.json() == {"detail": "This file is over 10 MB."}


def test_on_azure_a_refused_body_is_not_taken_for_a_save_and_a_good_one_is_confirmed(boss, monkeypatch):
    from app.db import copies

    confirmed = []

    async def confirm() -> bool:
        confirmed.append(1)
        return True

    monkeypatch.setattr(copies, "can_write", lambda: True)
    monkeypatch.setattr(copies, "write_confirmed", confirm)
    boss.app.state.azure_copies = True
    try:
        assert boss.post("/api/issues", data={"text": "hello"}, files={"file": ("a.png", b"\x89PNG\r\n\x1a\nxx")}).status_code == 200
        assert len(confirmed) == 1
        too_large = asyncio.run(_call(boss.app, "/api/issues", (_piece(1024 * 1024) for _ in range(20)), headers=[
            (b"cookie", f"xbrl_session={boss.cookies.get('xbrl_session')}".encode())]))
        assert too_large[0] in (413, 422) and len(confirmed) == 1
    finally:
        boss.app.state.azure_copies = False


# Plain answers ----------------------------------------------------------------

def test_a_request_that_is_not_valid_gets_one_sentence_without_what_was_sent(client):
    answer = client.post(LOGIN, content=b'{"email": NaN, "password": "hunter2hunter2"}',
                         headers={"Content-Type": "application/json"})
    assert answer.status_code == 422 and answer.json() == {"detail": "The email is missing or not valid."}
    assert client.post(LOGIN, content=b"{", headers={"Content-Type": "application/json"}).json() == {
        "detail": "The request could not be read."}


@pytest.mark.parametrize("path", [
    f"/api/runs/{10 ** 30}", f"/api/admin/audit?before={10 ** 30}", "/api/runs/1/events?after_id=" + "9" * 30,
    "/api/runs?updated_since=9999-12-31T23:59:59-23:00"])
def test_numbers_and_dates_out_of_range_are_refused(boss, path):
    answer = boss.get(path)
    assert answer.status_code in (404, 422) and isinstance(answer.json()["detail"], str)


def test_a_huge_run_number_or_page_name_is_no_error(client):
    assert client.get("/api/runs/" + "9" * 5000 + "/read").status_code == 401
    for path in ("/" + "A" * 5000, "/a%00b", "/%ff"):
        assert client.get(path).status_code == 200


def test_an_unexpected_error_is_a_plain_answer_with_the_safety_headers(client, monkeypatch, caplog):
    from app.auth import routes

    def broken(*_):
        raise RuntimeError("Revenue 1,234,567")

    monkeypatch.setattr(routes.lockout, "sign_in", broken)
    answer = client.post(LOGIN, json={"email": "a@b.com", "password": "x"})
    assert answer.status_code == 500 and answer.json() == {"detail": "That did not work. Try again."}
    assert "content-security-policy" in answer.headers and answer.headers["cache-control"] == "no-store"
    assert any(r.exc_info and "POST /api/auth/login/password" in r.getMessage() for r in caplog.records)


def test_api_answers_are_not_kept_by_the_browser_and_azure_adds_https_only(client, monkeypatch):
    health = client.get("/api/health").headers
    assert health["cache-control"] == "no-store" and "strict-transport-security" not in health
    assert "camera=()" in health["permissions-policy"] and "clipboard" not in health["permissions-policy"]
    assert health["cross-origin-opener-policy"] == health["cross-origin-resource-policy"] == "same-origin"
    assert client.get("/").headers.get("cache-control") != "no-store"
    monkeypatch.setenv("WEBSITE_SITE_NAME", "xbrl-test")
    assert "max-age=" in client.get("/api/health").headers["strict-transport-security"]


# Settings ---------------------------------------------------------------------

def test_a_model_name_that_cannot_be_shown_is_refused(boss):
    for name in ("gpt-\\ud800", "gpt-<b>", "gpt-6 luna"):
        answer = boss.put("/api/settings", content=f'{{"models": {{"review": "{name}"}}}}',
                          headers={"Content-Type": "application/json"})
        assert answer.status_code == 422, name
    gateway = "bedrock.anthropic.claude-sonnet-4-6"
    assert boss.put("/api/settings", json={"models": {"review": gateway}}).json()["models"]["review"] == gateway


def test_settings_and_the_audit_log_open_with_a_bad_value_already_saved(boss):
    bad = '{"review": "gpt-\\ud800"}'
    with db.connect() as conn:
        conn.execute("INSERT INTO settings VALUES ('models', ?, 'now', 'x'), ('house_style', '[', 'now', 'x')", (bad,))
        conn.execute("INSERT INTO audit_log(at, actor_email, action, target, detail_json) "
                     "VALUES ('now', 'x', 'setting_changed', 'models.review', ?)", (bad,))
    assert boss.get("/api/settings").json()["models"]["review"] == "gpt-6-luna"
    assert boss.get("/api/admin/audit").json()["events"][0]["detail"] == {"review": "gpt-?"}


# The log and the files --------------------------------------------------------

@pytest.mark.parametrize("text", ["/api/health?" + "a." * 100_000, "sk-" * 60_000, '"a-' * 60_000, "a://" * 50_000,
                                  "token " * 40_000, "bearer " * 40_000, '"' + "a" * 200_000])
def test_masking_a_long_text_takes_no_time_to_speak_of(text):
    started = time.perf_counter()
    mask(text)
    assert time.perf_counter() - started < 1   # was minutes at this length


def test_the_gateways_host_alone_is_masked(monkeypatch):
    monkeypatch.setenv("LLM_PROXY_URL", "https://Gateway.internal.example/v1/")
    assert mask("at https://Gateway.internal.example/v1 now") == "at [masked] now"
    assert mask("certificate for gateway.internal.example failed") == "certificate for [masked] failed"
    monkeypatch.setenv("LLM_PROXY_URL", "http://localhost:4000/v1")
    assert mask("dev@localhost signed in") == "dev@localhost signed in"


def _log_text() -> str:
    for handler in logging.getLogger().handlers:
        handler.flush()
    return "".join(path.read_text(encoding="utf-8") for path in server_log.log_files())


def test_a_long_message_is_cut_without_leaving_half_a_key(client):
    for shift in range(0, 60, 7):
        logging.getLogger("app.test").warning("x " * (server_log.MAX_MESSAGE // 2 - shift) + "sk-abcdEFGHijklMNOPqrstUVWX" * 90)
    text = _log_text()
    assert "(cut)" in text and "EFGH" not in text
    assert max(len(line) for line in text.splitlines()) < server_log.MAX_MESSAGE + 1200


def test_the_errors_behind_an_error_are_logged_without_their_words(client):
    log = logging.getLogger("app.test")
    words = "Quill" + "feather"   # apart, since a traceback shows the line of code itself
    try:
        try:
            float(words)
        except ValueError as first:
            raise ExceptionGroup(words, [KeyError(words)]) from first
    except ExceptionGroup:
        record = log.makeRecord("app.test", logging.ERROR, "f", 1, "Reading failed", (), __import__("sys").exc_info())
        logging.Formatter().format(record)   # another handler came first and left its own text on the record
        log.handle(record)
    text = _log_text()
    assert "Quillfeather" not in text
    for part in ("Reading failed", "ExceptionGroup", "Caused by: Traceback", "ValueError", "KeyError", "line "):
        assert part in text


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such file permissions")
def test_the_log_is_for_this_account_only(client):
    assert os.umask(0o077) == 0o077
    logging.getLogger("app.test").warning("a line")
    folder = output_dir() / "logs"
    files = list(folder.iterdir())
    assert files and all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files)


def test_deleted_rows_are_overwritten_in_the_database_file():
    with db.connect() as conn:
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
