"""The login lockout: it forgets old entries, and on Azure it counts the address Azure's front end
saw, not one the sender wrote."""
from __future__ import annotations

import time


def test_the_lockout_forgets_entries_once_their_time_has_passed(monkeypatch):
    from app.auth import lockout

    clock = [1000.0]
    monkeypatch.setattr(lockout.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(lockout.config, "login_lockout_seconds", lambda: 60)
    monkeypatch.setattr(lockout.config, "login_max_attempts", lambda: 5)
    for n in range(40):
        assert lockout.sign_in(f"person{n}@firm.com", "10.0.0.1")
    clock[0] += 61
    lockout.sign_in("late@firm.com", "10.0.0.1")
    assert sorted(lockout._state) == [("address", "", "10.0.0.1"), ("email", "late@firm.com", "10.0.0.1")]


def test_the_lockouts_memory_is_bounded(monkeypatch):
    from app.auth import lockout

    monkeypatch.setattr(lockout, "MAX_ENTRIES", 20)
    for n in range(100):
        lockout.sign_in("x" * 10_000 + str(n), f"10.0.1.{n}")
    assert len(lockout._state) == 20
    assert max(len(part) for key in lockout._state for part in key) < 300


def test_many_guesses_at_once_get_no_more_tries_than_one_after_another(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from app.auth import passwords
    from tests.conftest import login, make_user

    make_user("ana@firm.com")
    checked = []
    monkeypatch.setattr(passwords, "verify_password", lambda *_: checked.append(1) or time.sleep(0.05))
    with ThreadPoolExecutor(20) as pool:
        codes = [r.status_code for r in pool.map(lambda n: login(client, "ana@firm.com", f"guess-{n}"), range(20))]
    assert len(checked) == 5 and codes.count(401) == 5 and codes.count(429) == 15


def test_one_address_cannot_try_a_password_on_everyone_and_a_right_one_does_not_start_it_again():
    from app.auth import lockout

    tries = [lockout.sign_in(f"person{n}@firm.com", "10.0.0.1") for n in range(49)]
    assert all(tries)
    lockout.succeeded(lockout.sign_in("known@firm.com", "10.0.0.1"))   # a right password is not a failure...
    assert lockout.sign_in("person49@firm.com", "10.0.0.1").filled == ("address",)
    assert lockout.sign_in("person50@firm.com", "10.0.0.1") is None     # ...and does not clear the others'
    assert lockout.sign_in("person50@firm.com", "10.0.0.2")


def test_a_new_address_in_the_same_ipv6_network_is_the_same_sender():
    from app.auth import lockout

    assert all(lockout.sign_in("ana@firm.com", f"2001:db8:1:2::{n:x}") for n in range(5))
    assert lockout.sign_in("ana@firm.com", "2001:db8:1:2:ffff::1") is None
    assert lockout.sign_in("ana@firm.com", "2001:db8:1:3::1")
    assert lockout.network("::ffff:10.0.0.1") == "10.0.0.1"


def test_one_customers_many_ipv6_networks_run_out_together(monkeypatch):
    from app.auth import lockout

    monkeypatch.setattr(lockout.config, "login_max_attempts", lambda: 1)
    tries = [lockout.sign_in(f"person{n}@firm.com", f"2001:db8:1:{n:x}::1") for n in range(100)]
    assert all(tries) and tries[-1].filled == ("email", "site")
    assert lockout.sign_in("ana@firm.com", "2001:db8:1:ffff::1") is None
    assert lockout.sign_in("ana@firm.com", "2001:db8:2:1::1")                     # the next customer
    assert len(lockout.sign_in("ana@firm.com", "10.0.0.1").limits) == 2           # an IPv4 address has no wider one


def test_on_azure_the_lockout_counts_the_address_azure_saw_not_one_the_sender_wrote(client, monkeypatch):
    from tests.conftest import login, make_user

    monkeypatch.setenv("WEBSITE_SITE_NAME", "xbrl-test")
    make_user("ana@firm.com")
    for n in range(5):   # a new made-up address on each guess, as an attacker would send
        client.post("/api/auth/login/password", json={"email": "ana@firm.com", "password": "wrong"},
                    headers={"X-Forwarded-For": f"10.9.9.{n}, 203.0.113.7:{50000 + n}"})
    blocked = client.post("/api/auth/login/password", json={"email": "ana@firm.com", "password": "wrong"},
                          headers={"X-Forwarded-For": "10.9.9.99, 203.0.113.7:61000"})
    assert blocked.status_code == 429
    twice = client.post("/api/auth/login/password", json={"email": "ana@firm.com", "password": "wrong"},
                        headers=[("X-Forwarded-For", "10.9.9.98"), ("X-Forwarded-For", "203.0.113.7:61001")])
    assert twice.status_code == 429   # the header sent twice: the last line is Azure's
    elsewhere = client.post("/api/auth/login/password", json={"email": "ana@firm.com", "password": "correct-horse-1"},
                            headers={"X-Forwarded-For": "198.51.100.4:40000"})
    assert elsewhere.status_code == 200   # a colleague at another address is not locked out
