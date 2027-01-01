"""Plain answers for requests the app cannot use. None of them repeats what was sent: it may be a password,
or text that cannot be written back."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth import passwords
from app import uploads
from app.utils import file_worker

logger = logging.getLogger(__name__)


def _answer(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


def _sentence(errors: list[dict]) -> str:
    first = errors[0] if errors else {}
    where = first.get("loc", ())
    # The second part is the field's own name in this code, except for a field the route does not have.
    if len(where) > 1 and isinstance(where[1], str) and first.get("type") not in ("extra_forbidden", "json_invalid"):
        return f"The {where[1].replace('_', ' ')} is missing or not valid."
    return "The request could not be read."


async def _not_valid(request: Request, exc: RequestValidationError) -> JSONResponse:
    logger.info("Refused a request: %s", ", ".join(str(e.get("type")) for e in exc.errors()[:3]))
    return _answer(422, _sentence(exc.errors()))


async def _out_of_range(request: Request, exc: OverflowError) -> JSONResponse:
    logger.warning("A number in a request was out of range.", exc_info=exc)
    return _answer(422, "A number in the request is out of range.")


async def _not_text(request: Request, exc: UnicodeEncodeError) -> JSONResponse:
    logger.warning("Text in a request could not be stored.", exc_info=exc)
    return _answer(422, "The request has characters that cannot be used.")


async def _busy(request: Request, exc: passwords.Busy) -> JSONResponse:
    return _answer(429, "Too many people are signing in right now. Try again in a moment.")


async def _upload(request: Request, exc: uploads.UploadRefused) -> JSONResponse:
    return _answer(exc.status, str(exc))


async def _no_worker(request: Request, exc: file_worker.Busy) -> JSONResponse:
    return _answer(503, exc.sentence)


def install(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _not_valid)
    app.add_exception_handler(OverflowError, _out_of_range)
    app.add_exception_handler(UnicodeEncodeError, _not_text)
    app.add_exception_handler(passwords.Busy, _busy)
    app.add_exception_handler(uploads.UploadRefused, _upload)
    app.add_exception_handler(file_worker.Busy, _no_worker)
