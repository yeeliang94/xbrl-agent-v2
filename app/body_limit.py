"""How much a request may send, and how long it may take to send it.

Outside every other layer but the headers, because reading a body comes before most checks: without this,
anyone could fill the server's memory, or hold connections open, before signing in. The bytes are counted as
they arrive as well as read from Content-Length, which a sender can leave out.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import NamedTuple, Optional

from starlette.responses import JSONResponse

KB, MB = 1024, 1024 * 1024
LOGIN_PATH = "/api/auth/login/password"
# The routes that take a file, and the Settings limit each follows. A screenshot's limit is fixed.
_FILE_ROUTES = (
    (re.compile(r"^/api/runs$"), "document_upload_mb"),
    (re.compile(r"^/api/runs/\d+/(?:filled-workbook|starting-workbook|fills)$"), "workbook_upload_mb"),
    (re.compile(r"^/api/issues$"), None),
)
_ISSUE_FILE_MB = 10
# The file's wrapping in the form. A file a little over its limit still reaches the route, which names it.
_FORM_MARGIN = 1 * MB
_IDLE_SECONDS = 30.0   # the longest wait for the next piece of a body


class Limit(NamedTuple):
    size: int
    seconds: float        # for the whole body
    too_large: str


async def limit_for(method: str, path: str) -> Limit:
    if path == LOGIN_PATH or not path.startswith("/api/"):
        return Limit(16 * KB, 30.0, "This request is too large.")
    if method == "POST":
        for pattern, setting in _FILE_ROUTES:
            if pattern.match(path):
                megabytes = await asyncio.to_thread(_from_settings, setting) if setting else _ISSUE_FILE_MB
                return Limit(megabytes * MB + _FORM_MARGIN, 1800.0, f"This file is over {megabytes} MB.")
    return Limit(2 * MB, 60.0, "This request is too large.")


def _from_settings(name: str) -> int:
    from app.settings import store

    return store.technical_limits()[name]


class _BodyRefused(Exception):
    """Ends the reading inside the app. What the app then answers is replaced by the refusal."""


class BodyLimit:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        headers = {name: value for name, value in scope.get("headers", ())
                   if name in (b"content-length", b"transfer-encoding")}
        if scope["type"] != "http" or not headers:   # no body to come
            return await self.app(scope, receive, send)
        limit = await limit_for(scope["method"], scope["path"])
        declared = headers.get(b"content-length", b"")
        if declared.isdigit() and (len(declared) > 15 or int(declared) > limit.size):
            return await _refuse(413, limit.too_large)(scope, receive, send)

        deadline = time.monotonic() + limit.seconds
        received, complete, answering = 0, False, False
        refusal: Optional[JSONResponse] = None

        async def limited_receive():
            nonlocal received, complete, refusal
            if complete or answering:   # what follows is only the news that the browser has gone
                return await receive()
            if refusal is not None:
                raise _BodyRefused
            try:
                wait = min(_IDLE_SECONDS, deadline - time.monotonic())
                message = await asyncio.wait_for(receive(), max(wait, 0))
            except asyncio.TimeoutError:
                refusal = _refuse(408, "The request took too long to arrive. Try again.", close=True)
                raise _BodyRefused from None
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                complete = not message.get("more_body", False)
                if received > limit.size:
                    complete, refusal = False, _refuse(413, limit.too_large)
                    raise _BodyRefused
            return message

        async def guarded_send(message) -> None:
            nonlocal answering
            if refusal is None:
                answering = True
                await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyRefused:
            pass
        if refusal is not None and not answering:
            await refusal(scope, receive, send)


def _refuse(status: int, sentence: str, *, close: bool = False) -> JSONResponse:
    # A stalled sender is hung up on. One that sent too much is not: a browser still sending would report a
    # broken connection instead of the sentence.
    return JSONResponse({"detail": sentence}, status_code=status, headers={"Connection": "close"} if close else None)
