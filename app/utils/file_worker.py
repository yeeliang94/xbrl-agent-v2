"""Read files people upload in separate worker processes, so a file that hangs or eats memory inside a C library
stops its worker and never the server.

`run(function, *args, seconds=...)` calls a module-level function in a worker and returns its answer; `@in_worker`
does the same for every call of a function. Up to `WORKERS` workers start when first needed and are kept, since
starting one costs a few tenths of a second.

- **Deadline.** The parent kills the worker when the time is up, which also ends the read that waits for it.
- **Memory.** On Linux (Azure) a worker is held to a share of the machine's memory, and one that has grown large
  is replaced. macOS and Windows have no such limit here: only the deadline applies there.
- **Trust.** A worker is handed no secrets: its environment is a short list of names (`_KEPT_ENV`). It is started
  as a program, not with `multiprocessing`, which would load the server's own main module again. Its answer may
  hold only plain values (text, numbers, bytes, lists, dicts): the reader refuses every class and function, so a
  worker a file has taken over cannot run anything here. It still runs as the same user as the server, so this
  is a hurdle for such a file, not a wall.
- **Waiting.** A request waits up to `WAIT_SECONDS` for a place, and whole files past `MAX_WAITING` are turned
  away at once. A background job waits as long as it takes (`patient`): it holds nobody up, and failing a fill
  because others are uploading would only make a person start it again. Async code waits in threads of its own
  (`in_thread`), so waiting never uses up the threads that sign people in.
- **End.** A worker leaves when its input closes, so it goes with the server however the server ends. One busy at
  that moment is ended by its own watchdog, soon after its deadline.
"""
from __future__ import annotations

import asyncio
import atexit
import contextvars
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
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

logger = logging.getLogger(__name__)

WAIT_SECONDS = 60                # how long a request waits for a place
JOB_WAIT_SECONDS = 3600          # how long a background job does
MAX_WAITING = 6                  # whole files waiting for a place; each holds a thread every other request needs too
JOBS_EACH = 500                  # then a fresh worker takes over, giving back what the libraries leaked
MEMORY_BYTES = 2 * 1024 ** 3     # at most, on a machine with plenty
MEMORY_SHARE = 0.7               # of the machine's memory, for all workers together
LEAST_MEMORY = 512 * 1024 ** 2   # the largest genuine workbook tried took 345 MB
GROWN = 300 * 1024 ** 2          # a worker holding more than this after a job is replaced; most hold 150 to 180
MAX_ANSWER = 512 * 1024 ** 2
_GRACE = 5                       # a worker ends itself this long after its deadline, if nobody killed it
_SIZE = struct.Struct(">Q")
_KEPT_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR",
             "LD_LIBRARY_PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8")


def _machine_memory() -> int:
    """The machine's memory, or the container's when it is held to less."""
    found = [os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")] if hasattr(os, "sysconf") else []
    for place in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            found.append(int(Path(place).read_text()))
        except (OSError, ValueError):    # not there, or "max"
            pass
    return min(found, default=MEMORY_BYTES * 4)


# Two on a small machine, so each still has room for a large workbook.
WORKERS = 2 if os.cpu_count() == 1 or _machine_memory() < 2 * MEMORY_BYTES else 3
SLOW_WORKERS = WORKERS - 1       # uploads and workbooks never take every place, so pages are still drawn
IN_WORKER = False                # true inside a worker, where every call runs in place


class NotRead(Exception):
    """The file could not be read by a worker. `str()` is one plain sentence."""
    sentence = "This file could not be read safely, so it cannot be used. Save it again, or use a simpler copy."

    def __init__(self) -> None:
        super().__init__(self.sentence)


class TookTooLong(NotRead):
    sentence = "This file took too long to read, so it cannot be used. Save it again, or use a simpler copy."


class Busy(Exception):
    """No worker was free. Nothing is known about the file, so this is never turned into a refusal of it."""
    sentence = "The server is busy with other files, so try again in a minute."

    def __init__(self) -> None:
        super().__init__(self.sentence)


class WorkerError(RuntimeError):
    """A function failed in a worker with an error its caller did not name: a fault, not a refusal.
    `worker_frames` says where, for the server log: files, lines and error types, never a message, which can hold
    the document's text."""
    worker_frames: list[str] = []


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
        self.grown = False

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
            self.grown, *answer = _plain(self._read(size))
            return tuple(answer)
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
        return not self.grown and self.jobs < JOBS_EACH and self.process.poll() is None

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
_wait: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar("file_worker_wait", default=None)
_threads = ThreadPoolExecutor(max_workers=16, thread_name_prefix="file-worker-wait")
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


@contextmanager
def patient() -> Iterator[None]:
    """Background work: every call inside waits its turn, however busy the workers are."""
    token = _wait.set(JOB_WAIT_SECONDS)
    try:
        yield
    finally:
        _wait.reset(token)


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def in_thread(function: Callable, *args: Any, **kwargs: Any) -> Any:
    """`asyncio.to_thread` for a function that waits for a file worker, in threads kept for that."""
    call = functools.partial(contextvars.copy_context().run, function, *args, **kwargs)
    return await asyncio.get_running_loop().run_in_executor(_threads, call)


def run(function: Callable, *args: Any, seconds: float, refusals: tuple[type[Exception], ...] = (),
        slow: bool = False, **kwargs: Any) -> Any:
    """`function(*args, **kwargs)`, run in a worker within `seconds`. The function is found again there by its
    module and name, and returns plain values only.

    An exception of a class in `refusals` arrives as that class with its own sentence. Any other is a
    `WorkerError`. Raises `NotRead` (or `TookTooLong`) when the file gave no answer and `Busy` when no worker was
    free. `slow` is for whole files: such calls never take the last place."""
    if IN_WORKER:
        return function(*args, **kwargs)
    if _on_event_loop():
        raise RuntimeError(f"{_name(function)} would hold up the whole server here. Call it through `in_thread`.")
    patience = _wait.get()
    ends = time.monotonic() + (patience or WAIT_SECONDS)
    gates = [_slow_places, _places] if slow else [_places]
    held = []
    if slow and patience is None:
        if not _slow_line.acquire(blocking=False):
            raise Busy()
        held.append(_slow_line)
    try:
        for gate in gates:
            if not gate.acquire(timeout=max(0.0, ends - time.monotonic())):
                logger.warning("No file worker was free for %s within %s seconds.", _name(function), patience or WAIT_SECONDS)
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
    names, message, frames = answer
    if "builtins:MemoryError" in names:
        logger.warning("A file worker ran out of memory: %s.", _name(function))
        raise NotRead()
    by_name = {_name(kind): kind for kind in refusals}
    for name in names:           # the exception's own class, then those it is built on
        if name in by_name:
            raise by_name[name](message)
    error = WorkerError(f"{names[0]}: {message}")
    error.worker_frames = frames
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

def memory_limit(machine: int) -> int:
    return int(min(MEMORY_BYTES, max(LEAST_MEMORY, machine * MEMORY_SHARE / WORKERS)))


def _limit_memory() -> None:
    if sys.platform == "linux":
        import resource

        # What it writes to. RLIMIT_AS would also count libraries and address space that is only set aside.
        hard = resource.getrlimit(resource.RLIMIT_DATA)[1]
        limit = memory_limit(_machine_memory())
        limit = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
        resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))


def _held() -> int:
    """The memory this worker holds now. 0 where that is not known."""
    try:
        return int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def _frames(exc: Optional[BaseException]) -> list[str]:
    """Where an error and those behind it came from, without their messages."""
    out: list[str] = []
    while exc is not None and len(out) < 60:
        out += [f"{'/'.join(Path(f.filename).parts[-3:])}:{f.lineno} in {f.name} ({type(exc).__name__})"
                for f in traceback.extract_tb(exc.__traceback__)[-20:]]
        exc = exc.__cause__ or exc.__context__
    return out


def _answer(name: str, args: tuple, kwargs: dict) -> tuple:
    try:
        module, _, attribute = name.partition(":")
        return True, getattr(importlib.import_module(module), attribute)(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - every failure goes back to the caller
        return False, [_name(kind) for kind in type(exc).__mro__], str(exc), _frames(exc)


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
        answer = _answer(name, args, kwargs)
        answer = pickle.dumps((_held() > GROWN, *answer), protocol=5)
        answers.write(_SIZE.pack(len(answer)))
        answers.write(answer)
        answers.flush()
        faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    # The functions it runs import this module by its name, so the flag must be set on that copy.
    from app.utils.file_worker import serve as serve_jobs

    serve_jobs()
