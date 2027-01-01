"""Log in with the firm account, against a stand-in for the firm's sign-in service (docs/go-live-plan.md, C4)."""
from __future__ import annotations

import logging

import httpx
import pytest
from joserfc.jwk import RSAKey

from app import db
from app.auth import store
from app.auth.sso import attempts, routes, service, settings
from conftest import PASSWORD, login, make_user
from firm_service import FIELDS, ISSUER, SECRET, FirmService

BOSS, ANA = "boss@firm.com", "ana@firm.com"


@pytest.fixture
def firm(monkeypatch):
    stand_in = FirmService()
    monkeypatch.setattr(service, "_client", stand_in.client)
    monkeypatch.setenv(settings.SECRET_NAME, SECRET)
    monkeypatch.setattr(routes, "_failed", {})
    return stand_in


@pytest.fixture
def on(client, firm):
    """Firm account log in is on. Boss is an admin with a password; nobody is logged in or connected."""
    client.follow_redirects = False
    make_user(BOSS, is_admin=True)
    with db.connect() as conn:
        settings.save_passed(conn, settings.check(FIELDS), ISSUER, BOSS)
        settings.switch(conn, True, BOSS)
    return client


def add(email: str, *, is_admin: bool = False) -> None:
    """A person added while firm account log in is on: no password."""
    with db.connect() as conn:
        store.create_user(conn, email, email.split("@")[0], None, is_admin=is_admin)


def firm_log_in(client, firm, email: str, subject: str = ""):
    started = client.get("/api/auth/sso/start")
    assert started.status_code == 303 and started.headers["location"].startswith(f"{firm.issuer}/authorize?")
    return client.get("/api/auth/sso/callback", params=firm.authorize(started.headers["location"], email, subject))


def where(response) -> str:
    assert response.status_code == 303
    return response.headers["location"]


def actions() -> list[str]:
    with db.connect() as conn:
        return [row["action"] for row in store.list_audit(conn)]


def signed_in(client) -> bool:
    return client.get("/api/auth/me").status_code == 200


# Getting in -----------------------------------------------------------------------------------------------

def test_a_person_with_an_account_logs_in_and_stays_connected_when_their_email_changes(on, firm):
    add(ANA)
    assert where(firm_log_in(on, firm, "Ana@Firm.com", "a1")) == "/"
    assert on.get("/api/auth/me").json()["user"]["email"] == ANA
    assert on.get("/api/runs").status_code == 200
    on.post("/api/auth/logout")
    assert where(firm_log_in(on, firm, "ana.new-name@firm.com", "a1")) == "/"
    assert on.get("/api/auth/me").json()["user"]["email"] == ANA
    assert actions().count("sign_in_connected") == 1 and actions().count("sign_in") == 2


def test_the_secret_and_the_code_verifier_go_to_the_service_only(on, firm):
    add(ANA)
    started = on.get("/api/auth/sso/start")
    seen = started.headers["location"] + str(started.headers)
    kept = next(iter(attempts._kept.values()))
    assert SECRET not in seen and kept.verifier not in seen and kept.nonce in seen


@pytest.mark.parametrize("set_up, email, code", [
    (lambda: None, "new@firm.com", "no-account"),
    (lambda: (add(ANA), _disable(ANA)), ANA, "disabled"),
    (lambda: add("ana@elsewhere.com"), "ana@elsewhere.com", "not-firm"),
    (lambda: add("ana@notfirm.com"), "ana@notfirm.com", "not-firm"),
])
def test_who_is_refused_and_why(on, firm, set_up, email, code):
    set_up()
    assert where(firm_log_in(on, firm, email)) == f"/#/login/{code}"
    assert not signed_in(on)
    with db.connect() as conn:
        assert (store.fetch_user(conn, "new@firm.com")) is None


def _disable(email: str) -> None:
    with db.connect() as conn:
        store.set_disabled(conn, email, True)


def test_a_personal_google_account_is_refused_whatever_its_email(client, monkeypatch, firm):
    google = FirmService("https://accounts.google.com")
    monkeypatch.setattr(service, "_client", google.client)
    client.follow_redirects = False
    make_user(BOSS, is_admin=True)
    add(ANA)
    fields = {**FIELDS, "service_address": "https://accounts.google.com/.well-known/openid-configuration"}
    with db.connect() as conn:
        settings.save_passed(conn, settings.check(fields), google.issuer, BOSS)
        settings.switch(conn, True, BOSS)
    assert where(firm_log_in(client, google, ANA)) == "/#/login/not-firm"
    google.claims = {"hd": "firm.com"}
    assert where(firm_log_in(client, google, ANA)) == "/"


def test_only_someone_of_the_firm_can_put_a_refusal_in_the_audit_log(on, firm):
    firm_log_in(on, firm, "stranger@gmail.com")
    on.get("/api/auth/sso/callback", params={"state": "made-up", "code": "x"})
    assert "sign_in_refused" not in actions()
    firm_log_in(on, firm, "new@firm.com")
    assert actions().count("sign_in_refused") == 1


# The wrong person -----------------------------------------------------------------------------------------

def test_an_address_given_to_someone_new_does_not_open_the_old_account(on, firm):
    add(ANA)
    firm_log_in(on, firm, ANA, "the-first-ana")
    on.post("/api/auth/logout")
    assert where(firm_log_in(on, firm, ANA, "a-later-ana")) == "/#/login/other-account"
    assert not signed_in(on)


def test_someone_who_comes_back_is_connected_again_once_an_admin_enables_them(on, firm):
    add(ANA)
    firm_log_in(on, firm, ANA, "before")
    with db.connect() as conn:
        store.set_disabled(conn, ANA, True)
        store.set_disabled(conn, ANA, False)
    assert where(firm_log_in(on, firm, ANA, "after")) == "/"


def test_an_admin_with_a_password_gives_it_once_to_connect(on, firm):
    assert where(firm_log_in(on, firm, BOSS)) == "/#/login/connect"
    assert not signed_in(on)
    wrong = on.post("/api/auth/sso/connect", json={"password": "not-this-one"})
    assert wrong.status_code == 401 and wrong.json()["detail"] == "The password is wrong."
    right = on.post("/api/auth/sso/connect", json={"password": PASSWORD})
    assert right.status_code == 200 and right.json()["user"]["email"] == BOSS
    assert on.post("/api/auth/sso/connect", json={"password": PASSWORD}).status_code == 409   # used
    on.post("/api/auth/logout")
    assert where(firm_log_in(on, firm, BOSS)) == "/"


def test_guessing_the_admins_password_while_connecting_is_locked_out(on, firm):
    from app.settings import store as app_settings

    app_settings.update({"login": {"max_attempts": 3}}, BOSS)
    firm_log_in(on, firm, BOSS)
    for _ in range(3):
        assert on.post("/api/auth/sso/connect", json={"password": "a-guess"}).status_code == 401
    assert on.post("/api/auth/sso/connect", json={"password": PASSWORD}).status_code == 429


def test_connecting_needs_the_browser_that_logged_in(on, firm):
    firm_log_in(on, firm, BOSS)
    on.cookies.clear()
    assert on.post("/api/auth/sso/connect", json={"password": PASSWORD}).status_code == 409


# Answers that cannot be trusted ---------------------------------------------------------------------------

def test_an_answer_counts_once_in_the_browser_that_asked_and_in_time(on, firm, monkeypatch):
    add(ANA)
    answer = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
    kept = on.cookies.get("xbrl_firm_log_in")
    on.cookies.clear()
    assert where(on.get("/api/auth/sso/callback", params=answer)) == "/#/login/unfinished"
    on.cookies.set("xbrl_firm_log_in", kept)
    assert where(on.get("/api/auth/sso/callback", params=answer)) == "/"   # its own browser still can
    on.cookies.set("xbrl_firm_log_in", kept)
    asked = len(firm.calls)
    assert where(on.get("/api/auth/sso/callback", params=answer)) == "/#/login/unfinished"
    assert len(firm.calls) == asked   # refused here, not left to the service to notice
    on.cookies.clear()
    late = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
    monkeypatch.setattr(attempts, "KEEP_SECONDS", -1)
    assert where(on.get("/api/auth/sso/callback", params=late)) == "/#/login/unfinished"
    assert not signed_in(on)


@pytest.mark.parametrize("claims", [
    {"iss": "https://signin.other.com"}, {"aud": "another-app"}, {"aud": ["xbrl-agent", "another-app"]},
    {"aud": ["xbrl-agent", "another-app"], "azp": "another-app"}, {"nonce": "from-another-log-in"}, {"nonce": None},
    {"exp": 1_000_000_000}, {"exp": None}, {"sub": None}, {"sub": ""},
])
def test_a_statement_meant_for_something_else_is_refused(on, firm, claims):
    add(ANA)
    firm.claims = claims
    assert where(firm_log_in(on, firm, ANA)) == "/#/login/unavailable"
    assert not signed_in(on)


@pytest.mark.parametrize("sign_with", ["none", "HS256", RSAKey.generate_key(2048, {"kid": "one"}),
                                       RSAKey.generate_key(2048, {"kid": "two"})], ids=["none", "shared", "forged", "unknown"])
def test_a_statement_the_service_did_not_sign_is_refused(on, firm, sign_with):
    add(ANA)
    firm.sign_with = sign_with
    assert where(firm_log_in(on, firm, ANA)) == "/#/login/unavailable"
    assert not signed_in(on)


@pytest.mark.parametrize("claims, code", [({"email_verified": False}, "not-verified"),
                                          ({"email_verified": None}, "not-verified"), ({"email": None}, "no-email")])
def test_an_email_the_service_does_not_stand_behind_is_refused(on, firm, claims, code):
    add(ANA)
    firm.claims = claims
    assert where(firm_log_in(on, firm, ANA)) == f"/#/login/{code}"


def test_new_signing_keys_are_fetched_when_the_service_changes_them(on, firm):
    add(ANA)
    firm_log_in(on, firm, ANA)
    firm.key = RSAKey.generate_key(2048, {"kid": "next", "use": "sig"})
    assert where(firm_log_in(on, firm, ANA)) == "/"


@pytest.mark.parametrize("description", [
    {"token_endpoint": "http://signin.firm.com/token"}, {"jwks_uri": None}, {"issuer": "https://signin.other.com"}])
def test_a_service_that_describes_itself_wrongly_is_never_sent_the_secret(on, firm, description):
    firm.description = description
    assert where(on.get("/api/auth/sso/start")) == "/#/login/unavailable"
    assert all(call.method == "GET" for call in firm.calls)


def test_the_secret_goes_in_the_body_for_a_service_that_takes_it_there_as_google_does(on, firm):
    add(ANA)
    firm.description = {"token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"]}
    assert where(firm_log_in(on, firm, ANA)) == "/"


@pytest.mark.parametrize("description", [{"token_endpoint_auth_methods_supported": 5}, {"jwks_uri": f"{ISSUER}/odd"}])
def test_an_answer_of_the_wrong_shape_is_a_refusal_and_not_a_crash(on, firm, monkeypatch, description):
    add(ANA)
    firm.description = description
    real = firm._answer
    monkeypatch.setattr(firm, "_answer", lambda request: httpx.Response(200, json={"keys": 5})
                        if request.url.path == "/odd" else real(request))
    went = where(firm_log_in(on, firm, ANA))
    assert went == ("/#/login/unavailable" if "jwks_uri" in description else "/")


def test_a_service_that_is_down_or_says_no_sends_the_person_back_with_a_reason(on, firm):
    started = on.get("/api/auth/sso/start")
    state = firm.authorize(started.headers["location"], ANA)["state"]
    said_no = on.get("/api/auth/sso/callback", params={"state": state, "error": "access_denied", "error_description": "<b>"})
    assert where(said_no) == "/#/login/unfinished"
    service.forget()
    firm.down = True
    assert where(on.get("/api/auth/sso/start")) == "/#/login/unavailable"


def test_one_sender_cannot_fill_the_list_of_log_ins(on, firm, monkeypatch):
    monkeypatch.setattr(attempts, "MAX_EACH", 3)
    for _ in range(5):
        on.get("/api/auth/sso/start")
    assert len(attempts._kept) == 3 and sum(attempts._held.values()) == 3


def test_the_code_is_in_no_log(on, firm, caplog):
    from app.records import server_log

    server_log.setup_logging()
    access = logging.getLogger("uvicorn.access")
    line = access.makeRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                             ("1.2.3.4:5", "GET", "/api/auth/sso/callback?code=the-code&state=s", "1.1", 303), None)
    assert access.filter(line)
    text = (line if line is not True else line).getMessage()
    assert "/api/auth/sso/callback" in text and "the-code" not in text
    add(ANA)
    with caplog.at_level(logging.DEBUG):
        answer = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
        firm.claims = {"aud": "another-app"}
        on.get("/api/auth/sso/callback", params=answer)
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))
    assert ours and answer["code"] not in ours and answer["state"] not in ours and SECRET not in ours


def test_codes_being_swapped_at_once_are_limited_and_the_place_is_given_back(on, firm, monkeypatch):
    add(ANA)
    monkeypatch.setattr(service, "SWAPS_EACH", 0)
    assert where(firm_log_in(on, firm, ANA)) == "/#/login/unavailable"
    assert not any(call.method == "POST" for call in firm.calls)
    monkeypatch.setattr(service, "SWAPS_EACH", 1)
    firm.claims = {"aud": "another-app"}
    firm_log_in(on, firm, ANA)   # one that fails gives its place back too
    firm.claims = {}
    assert where(firm_log_in(on, firm, ANA)) == "/" and not service._swapping


# Changes while a log in is under way ----------------------------------------------------------------------

def change(**fields) -> None:
    with db.connect() as conn:
        settings.save_passed(conn, settings.check({**FIELDS, **fields}), ISSUER, BOSS)


@pytest.mark.parametrize("fields", [{"client_id": "another"}, {"email_domains": "group.firm.com"}])
def test_a_log_in_begun_under_settings_since_replaced_does_not_count(on, firm, fields):
    add(ANA)
    answer = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
    change(**fields)
    assert where(on.get("/api/auth/sso/callback", params=answer)) == "/#/login/unfinished"
    assert not signed_in(on)
    with db.connect() as conn:
        assert store.fetch_user(conn, ANA).firm_id is None


def test_an_admin_cannot_connect_under_settings_since_replaced(on, firm):
    firm_log_in(on, firm, BOSS)
    change(client_id="another")
    assert on.post("/api/auth/sso/connect", json={"password": PASSWORD}).status_code == 409


def test_a_log_in_under_way_when_it_is_turned_off_says_so(on, firm):
    add(ANA)
    answer = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
    with db.connect() as conn:
        settings.switch(conn, False, BOSS)
    assert where(on.get("/api/auth/sso/callback", params=answer)) == "/#/login/off"


def test_a_late_answer_in_one_tab_leaves_the_log_in_of_another_alone(on, firm):
    add(ANA)
    first = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
    second = firm.authorize(on.get("/api/auth/sso/start").headers["location"], ANA)
    assert where(on.get("/api/auth/sso/callback", params=first)) == "/#/login/unfinished"
    assert where(on.get("/api/auth/sso/callback", params=second)) == "/"


def test_someone_choosing_a_password_when_it_is_turned_on_is_not_left_stuck(client, firm):
    client.follow_redirects = False
    make_user(BOSS, is_admin=True)
    make_user(ANA, must_change_password=True)
    login(client, ANA)
    change()
    with db.connect() as conn:
        settings.switch(conn, True, BOSS)
    assert client.get("/api/auth/me").status_code == 401
    assert where(firm_log_in(client, firm, ANA)) == "/"


def test_enabling_someone_already_enabled_keeps_their_connection(on, firm):
    add(ANA)
    firm_log_in(on, firm, ANA, "ana")
    with db.connect() as conn:
        assert store.set_disabled(conn, ANA, False)
        assert store.fetch_user(conn, ANA).firm_id == "ana"


def test_a_service_that_never_finishes_its_answer_is_given_up_on(on, firm, monkeypatch):
    import asyncio

    class Dripping(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.01)
                yield b" "

    def client() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=Dripping())))
    monkeypatch.setattr(service, "_client", client)
    monkeypatch.setattr(service, "_CALL_SECONDS", 0.05)
    assert where(on.get("/api/auth/sso/start")) == "/#/login/unavailable"


def test_everyone_who_asks_while_the_service_hangs_shares_one_call(monkeypatch):
    import asyncio

    asked = []

    async def slow(address: str) -> str:
        asked.append(address)
        await asyncio.sleep(0.05)
        if len(asked) > 1:
            raise service.ServiceError("unavailable", "Down.")
        return "description"

    async def many() -> None:
        leaver = asyncio.create_task(service._remembered("a", slow))
        rest = [asyncio.create_task(service._remembered("a", slow)) for _ in range(50)]
        await asyncio.sleep(0.01)
        leaver.cancel()
        assert set(await asyncio.gather(*rest)) == {"description"} and len(asked) == 1
        failed = await asyncio.gather(*(service._remembered("b", slow) for _ in range(50)), return_exceptions=True)
        assert all(isinstance(e, service.ServiceError) for e in failed) and len(asked) == 2

    asyncio.run(many())


# Passwords while it is on ---------------------------------------------------------------------------------

def test_only_an_admin_can_use_a_password_and_the_refusal_does_not_say_so(on):
    make_user(ANA)
    refused, unknown = login(on, ANA), login(on, "nobody@firm.com")
    assert refused.status_code == 401 and refused.json() == unknown.json()
    assert login(on, BOSS).status_code == 200


def test_an_unused_temporary_password_does_not_stop_the_firm_account(on, firm):
    make_user(ANA, must_change_password=True)
    assert where(firm_log_in(on, firm, ANA)) == "/"
    assert on.get("/api/auth/me").json()["user"]["must_change_password"] is False
    assert on.get("/api/runs").status_code == 200
    changed = on.post("/api/auth/change-password", json={"new_password": "maple-orbit-4821"})
    assert changed.status_code == 403


def test_an_admin_in_by_firm_account_still_proves_a_temporary_password_before_changing_it(on, firm):
    add("second@firm.com", is_admin=True)
    login(on, BOSS)
    temporary = on.post("/api/admin/users/second@firm.com/reset-password").json()["temporary_password"]
    on.post("/api/auth/logout")
    firm_log_in(on, firm, "second@firm.com")
    on.post("/api/auth/sso/connect", json={"password": temporary})
    assert on.get("/api/runs").status_code == 200
    new = {"new_password": "maple-orbit-4821"}
    assert on.post("/api/auth/change-password", json=new).status_code == 403
    kept = on.post("/api/auth/change-password", json={"current_password": temporary, "new_password": temporary})
    assert kept.status_code == 422 and "different from the temporary one" in kept.json()["detail"]
    assert on.post("/api/auth/change-password", json={**new, "current_password": temporary}).status_code == 204
    assert on.get("/api/runs").status_code == 200


def test_a_temporary_password_that_has_run_out_is_no_proof_either(on, firm):
    add("second@firm.com", is_admin=True)
    firm_log_in(on, firm, "second@firm.com")
    on.post("/api/auth/logout")
    login(on, BOSS)
    temporary = on.post("/api/admin/users/second@firm.com/reset-password").json()["temporary_password"]
    on.post("/api/auth/logout")
    firm_log_in(on, firm, "second@firm.com")
    with db.connect() as conn:
        conn.execute("UPDATE users SET password_set_at = '2020-01-01T00:00:00.000000Z' WHERE email = 'second@firm.com'")
    late = on.post("/api/auth/change-password", json={"current_password": temporary, "new_password": "maple-orbit-4821"})
    assert late.status_code == 403 and "expired" in late.json()["detail"]
    with db.connect() as conn:
        assert store.fetch_user(conn, "second@firm.com").must_change_password


def test_adding_and_resetting_people_gives_no_password_but_for_an_admin(on):
    login(on, BOSS)
    added = on.post("/api/admin/users", json={"email": ANA, "name": "Ana"}).json()
    assert added["temporary_password"] is None and added["user"]["has_password"] is False
    outside = on.post("/api/admin/users", json={"email": "ana@gmail.com", "name": "Ana"})
    assert outside.status_code == 422 and "firm.com or group.firm.com" in outside.json()["detail"]
    assert on.post(f"/api/admin/users/{ANA}/reset-password").status_code == 409
    on.post(f"/api/admin/users/{ANA}/admin", json={"is_admin": True})
    assert on.post(f"/api/admin/users/{ANA}/reset-password").json()["temporary_password"]


def test_the_last_admin_with_their_own_password_cannot_be_lost(on, firm):
    add(ANA, is_admin=True)
    firm_log_in(on, firm, ANA)
    for path, body in (("disable", None), ("admin", {"is_admin": False}), ("reset-password", None)):
        refused = on.post(f"/api/admin/users/{BOSS}/{path}", json=body)
        assert refused.status_code == 409 and "only admin with their own password" in refused.json()["detail"], path
    make_user("third@firm.com", is_admin=True)
    assert on.post(f"/api/admin/users/{BOSS}/disable").status_code == 200


def test_with_it_off_again_the_last_admin_with_a_password_cannot_be_lost(on):
    add(ANA, is_admin=True)
    login(on, BOSS)
    on.put("/api/admin/firm-account", json={"on": False})
    firm_admin = on.cookies.get("xbrl_session")
    with db.connect() as conn:   # someone who came in with the firm account before it was turned off
        conn.execute("UPDATE sessions SET email = ?, method = 'firm'", (ANA,))
    assert firm_admin and on.post(f"/api/admin/users/{BOSS}/reset-password").status_code == 409
    for path, body in (("disable", None), ("admin", {"is_admin": False})):
        refused = on.post(f"/api/admin/users/{BOSS}/{path}", json=body)
        assert refused.status_code == 409 and "only admin with a password that works" in refused.json()["detail"], path
    with db.connect() as conn:
        conn.execute("UPDATE sessions SET email = ?, method = 'password'", (BOSS,))
    on.post(f"/api/admin/users/{ANA}/reset-password")
    with db.connect() as conn:   # a temporary password that has run out is no way in either
        given = store.fetch_user(conn, ANA).password_set_at
        conn.execute("UPDATE users SET password_set_at = '2020-01-01T00:00:00.000000Z' WHERE email = ?", (ANA,))
    assert on.post(f"/api/admin/users/{BOSS}/disable").status_code == 409
    with db.connect() as conn:
        conn.execute("UPDATE users SET password_set_at = ? WHERE email = ?", (given, ANA))
    assert on.post(f"/api/admin/users/{BOSS}/disable").status_code == 200


# Settings -------------------------------------------------------------------------------------------------

@pytest.fixture
def boss(client, firm):
    """An admin logged in with a password; nothing is set up yet."""
    client.follow_redirects = False
    make_user(BOSS, is_admin=True)
    login(client, BOSS)
    return client


def run_test(client, firm, email: str = BOSS, **changed):
    begun = client.post("/api/admin/firm-account/test", json={**FIELDS, **changed})
    assert begun.status_code == 200, begun.json()
    return client.get("/api/auth/sso/callback", params=firm.authorize(begun.json()["address"], email))


def view(client) -> dict:
    return client.get("/api/admin/firm-account").json()


def test_settings_are_saved_by_a_log_in_that_worked_and_then_can_be_turned_on(boss, firm):
    assert boss.get("/api/auth/methods").json() == {"firm_account": False}
    assert boss.put("/api/admin/firm-account", json={"on": True}).status_code == 409
    assert where(run_test(boss, firm)) == "/#/settings/system"
    now = view(boss)
    assert now["fields"] == FIELDS and now["passed_at"] and now["on"] is False and now["failed"] is None
    assert boss.put("/api/admin/firm-account", json={"on": True}).json()["on"] is True
    assert boss.get("/api/auth/methods").json() == {"firm_account": True}
    assert signed_in(boss)
    boss.post("/api/auth/logout")
    assert where(firm_log_in(boss, firm, BOSS)) == "/"   # the test connected the admin
    assert "setting_changed" in actions()


def test_a_failed_test_keeps_the_settings_in_use_and_what_was_typed(boss, firm):
    run_test(boss, firm)
    boss.put("/api/admin/firm-account", json={"on": True})
    firm.claims = {"aud": "xbrl-agent"}
    assert where(run_test(boss, firm, client_id="mistyped")) == "/#/settings/system"
    now = view(boss)
    assert now["on"] is True and now["fields"] == FIELDS
    assert now["failed"]["fields"]["client_id"] == "mistyped" and now["failed"]["sentence"]
    firm.claims = {}
    run_test(boss, firm)
    assert view(boss)["failed"] is None


def test_a_test_counts_only_for_the_admin_who_began_it_in_the_same_session(boss, firm):
    assert where(run_test(boss, firm, email="other@firm.com")) == "/#/settings/system"
    assert BOSS in view(boss)["failed"]["sentence"] and view(boss)["passed_at"] is None
    begun = boss.post("/api/admin/firm-account/test", json=FIELDS).json()
    boss.post("/api/auth/logout")
    login(boss, BOSS)
    late = boss.get("/api/auth/sso/callback", params=firm.authorize(begun["address"], BOSS))
    assert where(late) == "/#/settings/system" and view(boss)["passed_at"] is None
    assert "session here changed" in view(boss)["failed"]["sentence"]


def test_a_change_of_service_forgets_who_was_connected(on, firm, monkeypatch):
    add(ANA)
    firm_log_in(on, firm, ANA, "old-id")
    on.post("/api/auth/logout")
    login(on, BOSS)
    other = FirmService("https://live.firm.com")
    monkeypatch.setattr(service, "_client", other.client)
    run_test(on, other, service_address="https://live.firm.com/.well-known/openid-configuration")
    on.post("/api/auth/logout")
    assert where(firm_log_in(on, other, ANA, "new-id")) == "/"


def test_a_new_client_id_forgets_who_was_connected_since_their_ids_may_change(on, firm):
    add(ANA)
    firm_log_in(on, firm, ANA, "id-for-the-old-client")
    change(client_id="another")
    with db.connect() as conn:
        assert store.fetch_user(conn, ANA).firm_id is None
    add("bo@firm.com")
    firm_log_in(on, firm, "bo@firm.com", "bo")
    with db.connect() as conn:
        store.connect_firm_account(conn, "bo@firm.com", ISSUER, "bo")
    change(client_id="another", email_domains="firm.com")   # the same client: nobody is forgotten
    with db.connect() as conn:
        assert store.fetch_user(conn, "bo@firm.com").firm_id == "bo"


def test_a_test_never_moves_an_admin_to_another_firm_account(boss, firm):
    run_test(boss, firm)
    begun = boss.post("/api/admin/firm-account/test", json=FIELDS).json()
    boss.get("/api/auth/sso/callback", params=firm.authorize(begun["address"], BOSS, "someone-new"))
    assert "another firm account" in view(boss)["failed"]["sentence"]
    with db.connect() as conn:
        assert store.fetch_user(conn, BOSS).firm_id == f"id-of-{BOSS}"


def test_a_test_that_azure_cannot_keep_says_so_on_settings(boss, firm, monkeypatch):
    boss.app.state.azure_copies = True
    monkeypatch.setattr("app.db.copies.can_write", lambda: True)
    answers = iter([True, False])   # the request that begins the test, then the answer

    async def confirmed() -> bool:
        return next(answers)
    monkeypatch.setattr("app.db.copies.write_confirmed", confirmed)
    went = run_test(boss, firm)
    boss.app.state.azure_copies = False
    assert where(went) == "/#/settings/system" and "could not be confirmed" in view(boss)["failed"]["sentence"]
    # They are in use, and the page can tell: what was tested is what is saved.
    assert "in use" in view(boss)["failed"]["sentence"] and view(boss)["fields"] == view(boss)["failed"]["fields"]


def test_a_refused_test_keeps_its_own_reason_when_azure_cannot_confirm(boss, firm, monkeypatch):
    boss.app.state.azure_copies = True
    monkeypatch.setattr("app.db.copies.can_write", lambda: True)
    answers = iter([True, False])

    async def confirmed() -> bool:
        return next(answers, False)
    monkeypatch.setattr("app.db.copies.write_confirmed", confirmed)
    run_test(boss, firm, email="other@firm.com")
    boss.app.state.azure_copies = False
    assert view(boss)["failed"]["sentence"] == f"Log in with the firm account of {BOSS} to test."


def test_an_admins_failed_test_is_shown_to_them_alone(boss, firm):
    make_user("second@firm.com", is_admin=True)
    run_test(boss, firm, email="other@firm.com")
    assert view(boss)["failed"]
    boss.post("/api/auth/logout")
    login(boss, "second@firm.com")
    assert view(boss)["failed"] is None


def test_turning_off_what_is_off_saves_nothing(boss, firm):
    assert boss.put("/api/admin/firm-account", json={"on": False}).status_code == 200
    with db.connect() as conn:
        assert conn.execute("SELECT 1 FROM settings WHERE key = 'firm_account'").fetchone() is None


@pytest.mark.parametrize("host", ["999.1.1.1", "sign\u2026in.firm.com", "xn--"])
def test_an_address_no_service_can_have_is_a_plain_refusal(boss, monkeypatch, host):
    monkeypatch.setenv(settings.SECRET_NAME, SECRET)
    monkeypatch.setattr(service, "_client", lambda: httpx.AsyncClient())
    refused = boss.post("/api/admin/firm-account/test",
                        json={**FIELDS, "service_address": f"https://{host}/.well-known/openid-configuration"})
    assert refused.status_code == 422 and "service address" in refused.json()["detail"].lower()


@pytest.mark.parametrize("field, value", [
    ("app_address", ""), ("app_address", "http://xbrl.firm.com"), ("app_address", "https://xbrl.firm.com/app"),
    ("app_address", "https://someone@xbrl.firm.com"), ("service_address", "http://signin.firm.com/.well-known/openid-configuration"),
    ("service_address", "https://signin.firm.com"), ("client_id", "two words"), ("email_domains", ","),
    ("email_domains", "firm"), ("email_domains", "firm.com; other.com")])
def test_settings_that_cannot_work_are_refused_by_name_before_the_service_is_asked(boss, firm, field, value):
    refused = boss.post("/api/admin/firm-account/test", json={**FIELDS, field: value})
    assert refused.status_code == 422 and refused.json()["field"] == field and refused.json()["detail"]
    assert not firm.calls


def test_a_missing_or_wrong_secret_is_named(boss, firm, monkeypatch):
    monkeypatch.setenv(settings.SECRET_NAME, "not-the-one")
    run_test(boss, firm)
    assert "client ID and secret" in view(boss)["failed"]["sentence"]
    monkeypatch.delenv(settings.SECRET_NAME)
    missing = boss.post("/api/admin/firm-account/test", json=FIELDS)
    assert missing.status_code == 422 and settings.SECRET_NAME in missing.json()["detail"]
    assert view(boss)["secret_found"] is False


def test_a_secret_changed_since_the_test_needs_a_new_test_before_turning_on(boss, firm, monkeypatch):
    run_test(boss, firm)
    monkeypatch.setenv(settings.SECRET_NAME, "a-new-one-nobody-tried")
    refused = boss.put("/api/admin/firm-account", json={"on": True})
    assert refused.status_code == 409 and "secret has changed" in refused.json()["detail"]
    monkeypatch.setenv(settings.SECRET_NAME, SECRET)
    assert boss.put("/api/admin/firm-account", json={"on": True}).status_code == 200
    with db.connect() as conn:
        kept = conn.execute("SELECT value_json FROM settings WHERE key = 'firm_account'").fetchone()[0]
    assert SECRET not in kept


def test_it_cannot_be_turned_on_while_no_admin_has_a_password_of_their_own(boss, firm):
    run_test(boss, firm)
    with db.connect() as conn:
        conn.execute("UPDATE users SET password_hash = NULL")
    refused = boss.put("/api/admin/firm-account", json={"on": True})
    assert refused.status_code == 409 and "password of their own" in refused.json()["detail"]


def test_turning_it_off_says_how_many_have_no_password_and_lets_passwords_work_again(on):
    make_user("cy@firm.com")
    add(ANA)
    login(on, BOSS)
    assert view(on)["people_without_password"] == 1
    on.put("/api/admin/firm-account", json={"on": False})
    assert where(on.get("/api/auth/sso/start")) == "/#/login/off"
    assert login(on, "cy@firm.com").status_code == 200


def test_someone_who_is_not_an_admin_cannot_see_or_change_the_settings(client, firm):
    make_user(ANA)
    login(client, ANA)
    for method, path, body in (("GET", "", None), ("PUT", "", {"on": True}), ("POST", "/test", FIELDS)):
        assert client.request(method, f"/api/admin/firm-account{path}", json=body).status_code == 403
    assert "firm_account" not in client.get("/api/settings").json()


def test_on_azure_a_log_in_that_cannot_be_kept_is_refused(on, firm, monkeypatch):
    add(ANA)
    on.app.state.azure_copies = True
    monkeypatch.setattr("app.db.copies.can_write", lambda: False)
    assert where(firm_log_in(on, firm, ANA)) == "/#/login/unavailable"

    async def unconfirmed() -> bool:
        return False
    monkeypatch.setattr("app.db.copies.can_write", lambda: True)
    monkeypatch.setattr("app.db.copies.write_confirmed", unconfirmed)
    refused = firm_log_in(on, firm, ANA)
    assert where(refused) == "/#/login/unavailable" and "xbrl_session" not in refused.headers.get("set-cookie", "")
    on.app.state.azure_copies = False


def test_an_older_database_gains_what_this_needs(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv("XBRL_OUTPUT_DIR", str(tmp_path / "old"))
    (tmp_path / "old").mkdir()
    with sqlite3.connect(db.db_path()) as old:
        old.executescript("CREATE TABLE users (email TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', password_hash TEXT, "
                          "is_admin INTEGER NOT NULL DEFAULT 0, disabled INTEGER NOT NULL DEFAULT 0, must_change_password "
                          "INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, password_set_at TEXT, last_sign_in_at TEXT);"
                          "CREATE TABLE sessions (id TEXT PRIMARY KEY, email TEXT NOT NULL, created_at TEXT NOT NULL, "
                          "last_seen_at TEXT NOT NULL);"
                          "INSERT INTO users(email, created_at) VALUES ('a@firm.com', '2026'), ('b@firm.com', '2026');"
                          "INSERT INTO sessions VALUES ('s', 'a@firm.com', '2026', '2026');")
    db.init_db()
    with db.connect() as conn:
        assert store.fetch_session(conn, "s").method == store.PASSWORD
        assert store.fetch_user(conn, "b@firm.com").firm_id is None
