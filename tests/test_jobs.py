"""The job queue: run, fail, retry, maximum attempts and start-up recovery."""
from __future__ import annotations

import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.jobs import queue, worker
from tests.conftest import make_user


async def test_a_job_runs_to_done():
    job_id = queue.enqueue("test.echo")
    assert await worker.run_once(retry_delay=0) is True
    job = queue.get(job_id)
    assert job.status == "done" and job.attempts == 1 and job.last_error is None
    assert await worker.run_once(retry_delay=0) is False


async def test_a_failed_job_retries_then_succeeds():
    job_id = queue.enqueue("test.echo", {"fail_attempts": 1}, max_attempts=3)
    await worker.run_once(retry_delay=0)
    job = queue.get(job_id)
    assert job.status == "retry" and job.attempts == 1
    assert "Planned failure" in job.last_error
    await worker.run_once(retry_delay=0)
    job = queue.get(job_id)
    assert job.status == "done" and job.attempts == 2


async def test_a_job_stops_at_its_maximum_attempts():
    job_id = queue.enqueue("test.echo", {"fail_attempts": 99}, max_attempts=2)
    await worker.run_once(retry_delay=0)
    await worker.run_once(retry_delay=0)
    job = queue.get(job_id)
    assert job.status == "failed" and job.attempts == 2
    assert await worker.run_once(retry_delay=0) is False


async def test_a_retry_waits_for_its_delay():
    job_id = queue.enqueue("test.echo", {"fail_attempts": 1})
    await worker.run_once(retry_delay=60)
    assert await worker.run_once() is False
    assert queue.get(job_id).status == "retry"


async def test_a_job_with_no_handler_fails_with_a_reason():
    job_id = queue.enqueue("no.such.handler", max_attempts=1)
    await worker.run_once(retry_delay=0)
    job = queue.get(job_id)
    assert job.status == "failed" and "No handler" in job.last_error


def test_restart_recovery_leaves_nothing_working():
    retryable = queue.enqueue("test.echo", max_attempts=2)
    last_try = queue.enqueue("test.echo", max_attempts=1)
    assert queue.claim().id == retryable
    assert queue.claim().id == last_try
    assert queue.recover_after_restart() == 2
    for job_id in (retryable, last_try):
        job = queue.get(job_id)
        assert job.status == "retry" and job.attempts == 0
        assert job.last_error == queue.RESTART_ERROR


async def test_a_job_interrupted_on_its_last_attempt_can_still_run():
    job_id = queue.enqueue("test.echo", max_attempts=1)
    queue.claim()
    queue.recover_after_restart()
    assert await worker.run_once(retry_delay=0) is True
    job = queue.get(job_id)
    assert job.status == "done" and job.attempts == 1


_CALLS: list[int] = []


@worker.handler("test.counted")
def _counted(job) -> None:
    _CALLS.append(job.id)
    if job.payload.get("fail"):
        raise RuntimeError("Planned failure.")


@pytest.mark.parametrize("save, payload, status", [
    ("complete", {}, "done"),
    ("fail", {"fail": True}, "retry"),
])
async def test_a_database_error_while_saving_the_outcome_is_retried(monkeypatch, save, payload, status):
    _CALLS.clear()
    monkeypatch.setattr(worker, "SAVE_RETRY_SECONDS", 0)
    real = getattr(queue, save)
    errors = [sqlite3.OperationalError("database is locked") for _ in range(5)]

    def flaky(*args, **kwargs):
        if errors:
            raise errors.pop()
        return real(*args, **kwargs)

    monkeypatch.setattr(queue, save, flaky)
    job_id = queue.enqueue("test.counted", payload, max_attempts=3)
    await worker.run_once(retry_delay=0)
    assert queue.get(job_id).status == status
    assert _CALLS == [job_id]  # the handler ran once


def _filings(count: int) -> list[int]:
    make_user("owner@example.com")
    with db.connect() as conn:
        return [int(conn.execute("INSERT INTO runs(status, owner_email, created_at, updated_at) VALUES "
                                 "('extracting', 'owner@example.com', ?, ?)", (db.now(), db.now())).lastrowid)
                for _ in range(count)]


def _claim_all() -> list[queue.Job]:
    running: list[queue.Job] = []
    while (job := queue.claim(running)) is not None:
        running.append(job)
    return running


def test_a_second_filing_does_not_wait_for_the_first():
    first, second = _filings(2)
    for run_id in (first, second):
        for kind in ("extract", "notes", "reports"):
            queue.enqueue(kind, run_id=run_id)
    taken = [(j.run_id, j.kind) for j in _claim_all()]
    assert taken[:2] == [(first, "extract"), (second, "extract")]   # each filing gets started in turn
    assert len(taken) == 6


def test_a_third_filings_agents_wait_but_its_reading_does_not():
    runs = _filings(3)
    for run_id in runs:
        for kind in ("extract", "notes", "reports"):
            queue.enqueue(kind, run_id=run_id)
    queue.enqueue("read", run_id=runs[2])
    taken = [j.kind for j in _claim_all()]
    assert sum(k in queue.SPECIALISTS for k in taken) == queue.MAX_SPECIALISTS and "read" in taken


def test_two_jobs_of_a_kind_never_work_on_one_filing():
    run_id, = _filings(1)
    queue.enqueue("extract", run_id=run_id)
    queue.enqueue("extract", run_id=run_id)
    assert len(_claim_all()) == 1


async def test_a_job_that_keeps_stopping_the_server_is_given_up_once_and_its_records_say_so():
    ended = []
    worker.gives_up("test.counted")(lambda job, sentence: ended.append((job.id, sentence)))
    _CALLS.clear()
    job_id = queue.enqueue("test.counted", max_attempts=3)
    for _ in range(queue.MAX_RESTARTS + 1):
        assert queue.claim().id == job_id
        queue.recover_after_restart()
    assert await worker.run_once(retry_delay=0) is True
    assert queue.get(job_id).status == "failed" and _CALLS == []
    assert ended == [(job_id, worker.RESTARTED_TOO_OFTEN.format(n=queue.MAX_RESTARTS + 1))]


def test_the_app_recovers_on_start_and_its_worker_runs_the_job():
    from app.main import create_app

    job_id = queue.enqueue("test.echo")
    queue.claim()  # left "working", as if the server had crashed mid-job
    with TestClient(create_app()):
        deadline = time.monotonic() + 5
        while queue.get(job_id).status != "done" and time.monotonic() < deadline:
            time.sleep(0.05)
    job = queue.get(job_id)
    assert job.status == "done" and job.attempts == 1  # the interrupted attempt is not counted


async def test_giving_up_is_tried_again_when_the_database_is_busy(monkeypatch):
    ended = []

    def busy_once(job, sentence):
        ended.append(sentence)
        if len(ended) == 1:
            raise sqlite3.OperationalError("database is locked")
    worker.gives_up("test.counted")(busy_once)
    job_id = queue.enqueue("test.counted")
    for _ in range(queue.MAX_RESTARTS + 1):
        queue.claim()
        queue.recover_after_restart()
    assert await worker.run_once(retry_delay=0) is True
    assert len(ended) == 2 and queue.get(job_id).status == "failed"
