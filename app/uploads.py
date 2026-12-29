"""The files a request may bring: which routes take one, how large it may be, and reading it.

One table serves both the limit on a request's size (`app/body_limit.py`) and the route's own answer, so the two
cannot differ."""
from __future__ import annotations

import re
from typing import Optional

from fastapi import UploadFile

from app.documents.source_file import no_room
from app.settings import store as settings

MB = 1024 * 1024
DOCUMENT, WORKBOOK, SCREENSHOT = "document_upload_mb", "workbook_upload_mb", "screenshot"
SCREENSHOT_MB = 10
_ROUTES = (
    (re.compile(r"^/api/runs$"), DOCUMENT),
    (re.compile(r"^/api/runs/\d+/(?:filled-workbook|starting-workbook|fills)$"), WORKBOOK),
    (re.compile(r"^/api/issues$"), SCREENSHOT),
)


class UploadRefused(Exception):
    """`str()` is one plain sentence."""

    def __init__(self, status: int, sentence: str) -> None:
        super().__init__(sentence)
        self.status = status


def kind_for(method: str, path: str) -> Optional[str]:
    """The kind of file this route takes, or None."""
    return next((kind for pattern, kind in _ROUTES if method == "POST" and pattern.match(path)), None)


def limit_mb(kind: str) -> int:
    """The largest file of a kind. Settings decides, but for a screenshot."""
    return SCREENSHOT_MB if kind == SCREENSHOT else settings.technical_limits()[kind]


def too_large(megabytes: int) -> str:
    return f"This file is over {megabytes} MB."


def read(upload: UploadFile, kind: str) -> bytes:
    """The file's bytes, or UploadRefused. Never holds more than the limit plus a piece."""
    megabytes = limit_mb(kind)
    pieces, total = [], 0
    while piece := upload.file.read(MB):
        total += len(piece)
        if total > megabytes * MB:
            raise UploadRefused(413, too_large(megabytes))
        pieces.append(piece)
    if not total:
        raise UploadRefused(422, "This file is empty.")
    if full := no_room(total):
        raise UploadRefused(507, full)
    return b"".join(pieces)
