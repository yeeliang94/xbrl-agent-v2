"""The server log: one UTF-8 file a day under the output folder's `logs/`,
kept 30 days, as well as the console.

Each line carries `run=<id>` when it concerns a run, else `run=-`, so a run's
traces can pick its lines out. The run comes from `RUN_ID`, set by the job
worker around a job and by `run_context` around a request to
`/api/runs/<id>/...`. Lines are written straight to the day's file (no
renaming at midnight, which Windows refuses while the file is open).

Document text, keys and passwords never belong in the log; the code that
logs is written that way. As a second guard, every message is cut to
`MAX_MESSAGE` characters and goes through `app/utils/masking.mask`, and a
traceback keeps its frames and error types but not the errors' own words,
which can quote the document (`safe_traceback`).

A successful poll for news (`GET .../read`, `.../events` and
`.../rounds/<id>`, about once a second while a page is open) is not written
to the file; a failed one is.
"""
from __future__ import annotations

import logging
from time import perf_counter
import re
import sys
import traceback
from contextvars import ContextVar
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator, Optional, TextIO

from fastapi.responses import JSONResponse

from app.utils.masking import mask
from app.utils.paths import output_dir, safe_entry_path, safe_path

RUN_ID: ContextVar[Optional[int]] = ContextVar("run_id", default=None)
KEEP_DAYS = 30
FORMAT = "%(asctime)s %(levelname)s %(name)s run=%(run_id)s %(message)s"
_FILE = re.compile(r"^server-(\d{4}-\d{2}-\d{2})\.log$")
_LINE_START = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
# FORMAT's run field: after the date, time, level and logger name, so words in a message never count.
_RUN_FIELD = re.compile(r"^\S+ \S+ \S+ \S+ run=(\S+) ")
_POLL_PATH = re.compile(r"^/api/runs/\d+/(?:read|events|rounds/\d+)(?:\?|$)")
# Eighteen digits: more is no run, and would not fit the database's whole numbers.
_RUN_PATH = re.compile(r"^/api/runs/(\d{1,18})(?:/|$)")
MAX_MESSAGE = 8000
_CUT_MARGIN = 1000   # longer than any secret


def logs_dir() -> Path:
    return safe_path(output_dir() / "logs")


class _RunIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "run_id", None) is None:
            run_id = RUN_ID.get()
            record.run_id = run_id if run_id is not None else "-"
        return True


class _QuietPolls(logging.Filter):
    """Leaves out uvicorn's access line for a successful poll."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "uvicorn.access" or not isinstance(record.args, tuple) or len(record.args) < 5:
            return True
        _, method, path, _, status = record.args[:5]
        return not (method == "GET" and isinstance(path, str) and _POLL_PATH.match(path)
                    and isinstance(status, int) and status < 400)


_LOG_IN_ANSWER = "/api/auth/sso/callback"


class _NoLogInCodes(logging.Filter):
    """Cuts the query from uvicorn's access line for an answer of the firm's sign-in service: it holds the code
    of a log in under way. On the logger itself, so no handler gets it, the console Azure keeps included."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 5 and isinstance(record.args[2], str):
            path, asked, _ = record.args[2].partition("?")
            if asked and _LOG_IN_ANSWER in path.lower():
                record.args = (*record.args[:2], path, *record.args[3:])
        return True


def _error_code(exc: BaseException) -> str:
    """The error's code where it has one, such as SQLITE_BUSY: it helps, and holds no text from a document."""
    for name in ("sqlite_errorname", "errno", "status_code"):
        code = getattr(exc, name, None)
        if isinstance(code, int) or (name == "sqlite_errorname" and isinstance(code, str)):
            return f" ({code})"
    return ""


def safe_traceback(exc: Optional[BaseException]) -> str:
    """The frames and type of an error and of the errors behind it, without their messages. An error from a
    file worker brings the worker's own frames (`file_worker.WorkerError.worker_frames`)."""
    parts: list[str] = []
    waiting, seen = [(exc, "")], set()
    while waiting and len(seen) < 20:
        current, link = waiting.pop(0)
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        frames = "".join(traceback.format_tb(current.__traceback__))
        parts.append(f"{link}Traceback (most recent call last):\n{frames}{type(current).__name__}{_error_code(current)}")
        if worker_frames := getattr(current, "worker_frames", None):
            parts.append("In the file worker:\n" + "\n".join(f"  {frame}" for frame in worker_frames))
        if current.__cause__ is not None:
            waiting.append((current.__cause__, "Caused by: "))
        elif not current.__suppress_context__:
            waiting.append((current.__context__, "While handling: "))
        waiting += [(inner, "Together with: ") for inner in getattr(current, "exceptions", ())]
    return "\n".join(parts)


def _masked_message(message: str) -> str:
    """Cut before masking, so no message costs more than a few KB of work. The end of a cut message is
    dropped after masking: a secret split by the cut would no longer be recognised there."""
    if len(message) <= MAX_MESSAGE:
        return mask(message)
    return mask(message[:MAX_MESSAGE + _CUT_MARGIN])[:-_CUT_MARGIN] + " … (cut)"


class _MaskingFormatter(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        # A line break inside a message (an email, a file name, a model's words) would start what looks like a
        # new log line, so it is written as \n. Secrets are masked first: the masks look for a word start,
        # which an escaped break hides. Tracebacks are added after this and keep their lines.
        record.message = _masked_message(record.message).replace("\r", "\\r").replace("\n", "\\n")
        return super().formatMessage(record)

    def formatException(self, ei) -> str:
        return mask(safe_traceback(ei[1]))

    def format(self, record: logging.LogRecord) -> str:
        # Another handler's formatter may have left its own traceback text on the record, messages included.
        kept, record.exc_text = record.exc_text, None
        try:
            return super().format(record)
        finally:
            record.exc_text = kept


class DailyFileHandler(logging.Handler):
    """Appends to `server-YYYY-MM-DD.log` for the local day, opening the next
    day's file when the date changes and removing files past `KEEP_DAYS`."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self._day: Optional[date] = None
        self._stream: Optional[TextIO] = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
            today = date.today()
            if today != self._day or self._stream is None:
                self._open(today)
            self._stream.write(text + "\n")
            self._stream.flush()
        except Exception:  # noqa: BLE001 - logging must never end the work
            self.handleError(record)

    def _open(self, today: date) -> None:
        self._close_stream()
        self.folder.mkdir(parents=True, exist_ok=True)
        path = safe_path(self.folder / f"server-{today.isoformat()}.log")
        self._stream = open(path, "a", encoding="utf-8")
        self._day = today
        prune(self.folder, today)

    def _close_stream(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def close(self) -> None:
        self.acquire()
        try:
            self._close_stream()
        finally:
            self.release()
        super().close()


def _file_day(path: Path) -> Optional[date]:
    found = _FILE.match(path.name)
    if not found:
        return None
    try:
        return date.fromisoformat(found.group(1))
    except ValueError:
        return None


def prune(folder: Path, today: date) -> None:
    """Remove log files older than `KEEP_DAYS` days."""
    oldest = today - timedelta(days=KEEP_DAYS - 1)
    for path in folder.glob("server-*.log"):
        day = _file_day(path)
        if day is not None and day < oldest and not path.is_symlink():
            try:
                safe_entry_path(path).unlink()
            except OSError:
                pass   # in use or already gone; the next day tries again


def log_files() -> list[Path]:
    """The kept log files, oldest first. Only regular files named by date."""
    folder = logs_dir()
    if not folder.is_dir():
        return []
    oldest = date.today() - timedelta(days=KEEP_DAYS - 1)
    files = [p for p in folder.iterdir() if _file_day(p) is not None and _file_day(p) >= oldest
             and p.is_file() and not p.is_symlink()]
    return sorted(files, key=lambda p: p.name)


def lines_for_run(run_id: int) -> Iterator[str]:
    """Every log line carrying `run=<run_id>`, with the traceback lines that follow it."""
    wanted = str(int(run_id))
    for path in log_files():
        keep = False
        with open(safe_path(path), encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if _LINE_START.match(line):
                    found = _RUN_FIELD.match(line)
                    keep = found is not None and found.group(1) == wanted
                if keep:
                    yield line if line.endswith("\n") else line + "\n"


def setup_logging() -> None:
    """Send the app's log to the console and to the day's file under the
    current output folder. Safe to call again (each app start does)."""
    root = logging.getLogger()
    formatter = _MaskingFormatter(FORMAT)
    targets = [root, logging.getLogger("uvicorn"), logging.getLogger("uvicorn.access")]
    for logger in targets:
        for old in [h for h in logger.handlers if isinstance(h, DailyFileHandler)]:
            logger.removeHandler(old)
            old.close()
    if root.level == logging.NOTSET or root.level > logging.INFO:
        root.setLevel(logging.INFO)
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(kept, _NoLogInCodes) for kept in access.filters):
        access.addFilter(_NoLogInCodes())
    file_handler = DailyFileHandler(logs_dir())
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_RunIdFilter())
    file_handler.addFilter(_QuietPolls())
    for logger in targets:
        # uvicorn's own loggers do not pass lines up to the root, so the file
        # handler is added to them too. Without uvicorn they have no handlers
        # and pass lines up, so the root's copy is enough.
        if logger is root or not logger.propagate:
            logger.addHandler(file_handler)
    # uvicorn's own console handlers too: Azure keeps what the console prints.
    for logger in targets:
        for handler in logger.handlers:
            if type(handler) is logging.StreamHandler and not getattr(handler, "_xbrl_console", False):
                handler.setFormatter(formatter)
                handler.addFilter(_RunIdFilter())
                handler._xbrl_console = True  # type: ignore[attr-defined]
    if not _has_console(root):
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(formatter)
        console.addFilter(_RunIdFilter())
        console._xbrl_console = True  # type: ignore[attr-defined]
        root.addHandler(console)


def _has_console(root: logging.Logger) -> bool:
    return any(type(h) is logging.StreamHandler or type(h).__name__ == "LogCaptureHandler" for h in root.handlers)


async def run_context(request, call_next):
    """Middleware: lines logged while serving `/api/runs/<id>/...` carry that run. An error no route handled
    is logged here, where its run is known, and answered with one plain sentence."""
    found = _RUN_PATH.match(request.url.path)
    token = RUN_ID.set(int(found.group(1))) if found else None
    started = perf_counter()
    try:
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.append("Server-Timing", f"app;dur={(perf_counter() - started) * 1000:.2f}")
        return response
    except Exception:  # noqa: BLE001 - logged in full; the answer says nothing about the cause
        route = getattr(request.scope.get("route"), "path", "no route")   # its pattern: a real path can hold an email
        logging.getLogger(__name__).exception("A request failed: %s %s", request.method, route)
        return JSONResponse(status_code=500, content={"detail": "That did not work. Try again."})
    finally:
        if token is not None:
            RUN_ID.reset(token)
