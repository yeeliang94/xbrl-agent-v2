"""The one worker loop and the handler registry.

A handler is a named function registered in code with `@handler("name")`. It
receives the claimed `Job`. It may be a plain or an async function. Raising
any exception counts as a failed attempt.

The worker runs several jobs at once: the figures, notes and reports agents of a
filing side by side (decision record 4, item 6), two filings at a time, with
room left for reading, correction rounds and fills (`queue.claim`). Each job's
writes stay short; the note renderer draws one picture
at a time behind its own lock.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import sqlite3
from typing import Awaitable, Callable, Union

from app.db import copies
from app.jobs import queue
from app.records import server_log
from app.utils import file_worker

logger = logging.getLogger(__name__)

Handler = Callable[[queue.Job], Union[None, Awaitable[None]]]
_HANDLERS: dict[str, Handler] = {}
_GIVE_UP: dict[str, Callable[[queue.Job, str], object]] = {}
RESTARTED_TOO_OFTEN = ("The server stopped {n} times while this was working, so it was not started again. What was "
                       "saved is kept. Try again, or ask an admin to look at the server log.")

POLL_SECONDS = 0.5
# Retry the outcome only, never the paid work. Cancellation still hands off to recovery.
MAX_SAVE_DELAY = 30.0
SAVE_RETRY_SECONDS = 0.5


def handler(kind: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        if kind in _HANDLERS:
            raise ValueError(f"A handler named {kind!r} is already registered.")
        _HANDLERS[kind] = fn
        return fn
    return register


def gives_up(kind: str):
    """Registers what ends a kind's work for good, in the run's own records, when its job is given up:
    a function of the job and the plain sentence saying why."""
    def register(fn):
        _GIVE_UP[kind] = fn
        return fn
    return register


async def _save_outcome(job: queue.Job, save: Callable[..., object], *args, **kwargs) -> None:
    delay = SAVE_RETRY_SECONDS
    attempt = 0
    while True:
        try:
            await asyncio.to_thread(save, *args, **kwargs)
            if attempt:
                logger.info("Job %s (%s) outcome saved after %s retries.", job.id, job.kind, attempt)
            return
        except sqlite3.OperationalError:
            attempt += 1
            logger.exception("Job %s (%s) outcome could not be saved (attempt %s). Retrying in %.1fs.",
                             job.id, job.kind, attempt, delay)
            await asyncio.sleep(delay)
            delay = min(MAX_SAVE_DELAY, delay * 2)


async def run_once(*, retry_delay: float = queue.RETRY_DELAY_SECONDS, running=()) -> bool:
    """Claim and run one due job. Returns False when none was due."""
    job = await asyncio.to_thread(queue.claim, tuple(running))
    if job is None:
        return False
    await _run(job, retry_delay)
    return True


async def _run(job: queue.Job, retry_delay: float = queue.RETRY_DELAY_SECONDS) -> None:
    fn = _HANDLERS.get(job.kind)
    # Lines logged while this job works carry its run (app/records/server_log.py).
    token = server_log.RUN_ID.set(job.run_id)
    try:
        if fn is None:
            raise LookupError(f"No handler is registered for jobs of kind {job.kind!r}.")
        if job.restarted_too_often:
            sentence = RESTARTED_TOO_OFTEN.format(n=job.restarts)
            logger.error("Job %s (%s) was cut short by %s server stops; it is given up.", job.id, job.kind,
                         job.restarts)
            if job.kind in _GIVE_UP:
                await _save_outcome(job, _GIVE_UP[job.kind], job, sentence)
            raise RuntimeError(sentence)
        with file_worker.patient():
            if inspect.iscoroutinefunction(fn):
                await fn(job)
            else:
                await asyncio.to_thread(fn, job)
    except asyncio.CancelledError:
        # Shutting down mid-job: the next start-up marks it for retry.
        raise
    except Exception as exc:  # noqa: BLE001 - every handler failure is recorded
        logger.warning("Job %s (%s) failed: %s", job.id, job.kind, exc)
        await _save_outcome(job, queue.fail, job.id, f"{type(exc).__name__}: {exc}",
                            retry_delay=retry_delay, for_good=job.restarted_too_often)
    else:
        await _save_outcome(job, queue.complete, job.id)
    finally:
        server_log.RUN_ID.reset(token)
        copies.request_save()   # on Azure, a copy of the database soon after each job


async def run_forever(stop: asyncio.Event, *, max_at_once: int = queue.MAX_AT_ONCE) -> None:
    """The worker loop started with the app: up to `max_at_once` jobs at a
    time, chosen by `queue.claim`. On stop, jobs still working are
    cancelled; start-up recovery hands them back."""
    running: dict[asyncio.Task, queue.Job] = {}
    try:
        while not stop.is_set():
            job = None
            if len(running) < max_at_once:
                try:
                    job = await asyncio.to_thread(queue.claim, tuple(running.values()))
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - a database hiccup must not end the loop
                    logger.exception("The job worker hit an error; it will keep going.")
            if job is not None:
                running[asyncio.create_task(_run(job))] = job
                continue
            waits = [*running, asyncio.ensure_future(stop.wait())]
            done, _ = await asyncio.wait(waits, timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            waits[-1].cancel()
            for task in [t for t in running if t.done()]:
                running.pop(task)
                if not task.cancelled() and task.exception() is not None:
                    logger.error("A job task ended on an error: %s", task.exception())
    finally:
        for task in running:
            task.cancel()
        if running:
            await asyncio.gather(*running, return_exceptions=True)


# Register the built-in handlers.
from app.jobs import handlers as _handlers  # noqa: E402,F401
