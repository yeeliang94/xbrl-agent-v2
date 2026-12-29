"""Read files people upload in separate worker processes, so a file that hangs or eats memory inside a C library
stops its worker and never the server.

`run(function, *args, seconds=...)` calls a module-level function in a worker and returns its answer; `@in_worker`
does the same for every call of a function. Up to `WORKERS` workers start when first needed and are kept, since
starting one costs a few tenths of a second.

- **Deadline.** The parent kills the worker when the time is up, which also ends the read that waits for it.
- **Memory.** On Linux (Azure) a worker is held to `MEMORY_BYTES`. macOS and Windows have no such limit here: only
  the deadline applies there.
- **Trust.** A worker gets no secrets: its environment is a short list of names (`_KEPT_ENV`). It is started as a
  program, not with `multiprocessing`, which would load the server's own main module again. Its answer may hold
  only plain values (text, numbers, bytes, lists, dicts): the reader refuses every class and function, so a worker
  a file has taken over cannot run anything here.
- **End.** A worker leaves when its input closes, so it goes with the server however the server ends. One busy at
  that moment is ended by its own watchdog, soon after its deadline.
"""
from __future__ import annotations

import atexit
import faulthandler
import functools
import importlib
import io
import logging
import os
import pickle
import signal
import struct
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

WORKERS = 3
SLOW_WORKERS = WORKERS - 1       # uploads and workbooks never take every place, so pages are still drawn
WAIT_SECONDS = 60                # how long a call waits for a place
MAX_WAITING = 6                  # whole files waiting for a place; each holds a thread every other request needs too
JOBS_EACH = 500                  # then a fresh worker takes over, giving back what the libraries leaked
MEMORY_BYTES = 2 * 1024 ** 3
MAX_ANSWER = 512 * 1024 ** 2
_GRACE = 5                       # a worker ends itself this long after its deadline, if nobody killed it
_SIZE = struct.Struct(">Q")
_KEPT_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR",
             "LD_LIBRARY_PATH", "PYTHONDONTWRITEBYTECODE")

IN_WORKER = False                # true inside a worker, where every call runs in place


class NotRead(Exception):
    """The file could not be read by a worker. `str()` is one plain sentence."""
    sentence = "This file could not be read safely, so it cannot be used. Save it again, or use a simpler copy."

    def __init__(self) -> None:
        super().__init__(self.sentence)


class TookTooLong(NotRead):
    sentence = "This file took too long to read, so it cannot be used. Save it again, or use a simpler copy."


class Busy(NotRead):
    sentence = "The server is busy with other files, so try again in a minute."


class WorkerError(RuntimeError):
    """A function failed in a worker with an error its caller did not name: a fault, not a refusal."""


class _PlainValues(pickle.Unpickler):
    def find_class(self, module: str, name: str):
        raise pickle.UnpicklingError(f"A worker's answer may hold only plain values, not {module}.{name}.")


def _plain(answer: bytes) -> tuple:
    try:
        return _PlainValues(io.BytesIO(answer)).load()
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with it, the worker is not to be trusted again
        raise EOFError("The answer could not be read.") from exc


def _name(thing: Any) -> str:
    return f"{thing.__module__}:{thing.__qualname__}"


class _Worker:
    def __init__(self) -> None:
        env = {name: os.environ[name] for name in _KEPT_ENV if name in os.environ}
        env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)   # Azure finds the libraries this way
        self.process = subprocess.Popen([sys.executable, "-m", __name__], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.jobs = 0

    def ask(self, job: tuple, seconds: float) -> tuple:
        """The worker's answer. Raises TookTooLong, or NotRead when the worker died."""
        late = threading.Event()

        def stop() -> None:
            late.set()
            self.process.kill()

        self.jobs += 1
        timer = threading.Timer(seconds, stop)
        timer.daemon = True
        timer.start()
        try:
            pickle.dump(job, self.process.stdin, protocol=5)
            self.process.stdin.flush()
            size = _SIZE.unpack(self._read(_SIZE.size))[0]
            if size > MAX_ANSWER:
                raise EOFError("The answer is too large.")
            return _plain(self._read(size))
        except (OSError, EOFError) as exc:
            self.close()
            logger.warning("A file worker was stopped: %s (%s after %s job(s), exit code %s).", job[0],
                           "over its time" if late.is_set() else type(exc).__name__, self.jobs,
                           self.process.returncode)
            raise (TookTooLong if late.is_set() else NotRead)() from exc
        except BaseException:    # half a job may be in the pipe, so nothing more can be sent
            self.close()
            raise
        finally:
            timer.cancel()
            timer.join()         # a timer about to fire must not kill the next job
            if late.is_set():
                self.close()

    def _read(self, size: int) -> bytes:
        data = self.process.stdout.read(size)
        if len(data) < size:
            raise EOFError("The worker ended.")
        return data

    def usable(self) -> bool:
        return self.jobs < JOBS_EACH and self.process.poll() is None

    def close(self) -> None:
        self.process.kill()
        self.process.wait()
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except OSError:      # what was still to be sent has nobody to read it
                pass


_places = threading.BoundedSemaphore(WORKERS)
_slow_places = threading.BoundedSemaphore(SLOW_WORKERS)
_slow_line = threading.BoundedSemaphore(SLOW_WORKERS + MAX_WAITING)
_lock = threading.Lock()
_idle: list[_Worker] = []
_all: set[_Worker] = set()


def _take() -> _Worker:
    with _lock:
        while _idle:
            worker = _idle.pop()
            if worker.usable():
                return worker
            _all.discard(worker)
            worker.close()
    try:
        worker = _Worker()
    except OSError as exc:       # the machine has no room for another process
        logger.exception("A file worker could not be started.")
        raise Busy() from exc
    with _lock:
        _all.add(worker)
    return worker


def _give_back(worker: _Worker) -> None:
    with _lock:
        if worker.usable():
            _idle.append(worker)
            return
        _all.discard(worker)
    worker.close()


@atexit.register
def stop_all() -> None:
    """End every worker. Called when the server ends; a later call starts new ones."""
    with _lock:
        workers = list(_all)
        _all.clear()
        _idle.clear()
    for worker in workers:
        worker.close()


def run(function: Callable, *args: Any, seconds: float, refusals: tuple[type[Exception], ...] = (),
        slow: bool = False, **kwargs: Any) -> Any:
    """`function(*args, **kwargs)`, run in a worker within `seconds`. The function is found again there by its
    module and name, and returns plain values only.

    An exception of a class in `refusals` arrives as that class with its own sentence. Any other is a
    `WorkerError` carrying the worker's traceback. Raises `NotRead` (`TookTooLong`, `Busy`) when there is no
    answer. `slow` is for whole files: such calls never take the last place."""
    if IN_WORKER:
        return function(*args, **kwargs)
    ends = time.monotonic() + WAIT_SECONDS
    gates = [_slow_places, _places] if slow else [_places]
    held = []
    if slow:
        if not _slow_line.acquire(blocking=False):
            raise Busy()
        held.append(_slow_line)
    try:
        for gate in gates:
            if not gate.acquire(timeout=max(0.0, ends - time.monotonic())):
                logger.warning("No file worker was free for %s within %s seconds.", _name(function), WAIT_SECONDS)
                raise Busy()
            held.append(gate)
        worker = _take()
        try:
            done, *answer = worker.ask((_name(function), args, kwargs, seconds), seconds)
        finally:
            _give_back(worker)
    finally:
        for gate in held:
            gate.release()
    if done:
        return answer[0]
    names, message, trace = answer
    if "builtins:MemoryError" in names:
        logger.warning("A file worker ran out of memory: %s.", _name(function))
        raise NotRead()
    by_name = {_name(kind): kind for kind in refusals}
    for name in names:           # the exception's own class, then those it is built on
        if name in by_name:
            raise by_name[name](message)
    error = WorkerError(f"{names[0]}: {message}")
    error.add_note(f"In the file worker:\n{trace}")
    raise error


def in_worker(*, seconds: float, refusals: tuple[type[Exception], ...] = (), slow: bool = False,
              refuse_as: Optional[type[Exception]] = None) -> Callable:
    """Run every call of the function through `run`. `refuse_as` is the caller's own refusal for a file no worker
    could read."""
    def wrap(function: Callable) -> Callable:
        @functools.wraps(function)
        def call(*args: Any, **kwargs: Any) -> Any:
            if IN_WORKER:
                return function(*args, **kwargs)
            try:
                return run(call, *args, seconds=seconds, refusals=refusals, slow=slow, **kwargs)
            except NotRead as exc:
                if refuse_as is None:
                    raise
                raise refuse_as(str(exc)) from exc
        return call
    return wrap


# Inside a worker ---------------------------------------------------------------

def _limit_memory() -> None:
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))


def _answer(name: str, args: tuple, kwargs: dict) -> tuple:
    try:
        module, _, attribute = name.partition(":")
        return True, getattr(importlib.import_module(module), attribute)(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - every failure goes back to the caller
        return False, [_name(kind) for kind in type(exc).__mro__], str(exc), traceback.format_exc()


def serve() -> None:
    """A worker's whole life: one job at a time from its input, until that closes."""
    global IN_WORKER
    IN_WORKER = True
    signal.signal(signal.SIGINT, signal.SIG_IGN)     # Ctrl+C is for the server; the worker follows it
    _limit_memory()
    if hasattr(os, "nice"):
        os.nice(5)               # on a machine with one core, the server comes first
    # The answers keep the pipe to themselves: whatever a library prints goes nowhere.
    answers = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    while True:
        try:
            name, args, kwargs, seconds = pickle.load(sys.stdin.buffer)
        except EOFError:
            return
        faulthandler.dump_traceback_later(seconds + _GRACE, exit=True)
        answer = pickle.dumps(_answer(name, args, kwargs), protocol=5)
        answers.write(_SIZE.pack(len(answer)))
        answers.write(answer)
        answers.flush()
        faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    # The functions it runs import this module by its name, so the flag must be set on that copy.
    from app.utils.file_worker import serve as serve_jobs

    serve_jobs()
