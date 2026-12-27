"""An agent's conversation, kept as it grows, so work cut short carries on instead of starting over.

After each of its tool turns the conversation so far is on disk, under the run's own folder: a new file per
turn, each written whole, holding only what that turn added. When the server stops mid-work, or the model
service fails for good, the next attempt takes the conversation up from its last whole turn. What the agent
saved is in the database either way; this keeps what it had read and worked out.

A conversation is only taken up by the same work: the same model, instructions, tools and `key` (the caller
puts the setup version in it). It is dropped once the work ends in any way a new attempt should not repeat.
"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from pydantic_ai.exceptions import ModelQuotaExceededError
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelRequest

from app.agents import resilience
from app.utils.atomic_io import write_bytes_atomic
from app.utils.paths import output_dir, safe_path

logger = logging.getLogger(__name__)

INTERRUPTED = ("Your work was interrupted here and now carries on. What you saved is kept, but your last few saves "
               "may be missing and a person may have changed some of it since, so go by what is saved now. Carry on "
               "from where you were; do not start again.")


@dataclass(frozen=True)
class Resume:
    """How one agent run is taken up again. `key` names the work and everything that must not have changed;
    `standing` says, in the message that takes it up, what is saved now."""
    key: str
    standing: str = ""


def worth_taking_up(exc: BaseException) -> bool:
    """Whether a failure came from outside the conversation, so taking it up again can succeed."""
    return (resilience.is_retryable(exc) or isinstance(exc, (ModelQuotaExceededError, sqlite3.Error, OSError))
            or resilience.status_code_of(exc) in (401, 403))


class SavedTurns:
    """The kept conversation of one agent run. No method raises: losing it only costs a fresh start."""

    def __init__(self, run_id: int, name: str, resume: Resume, model_id: str, instructions: str,
                 tools: list[str]) -> None:
        self.resume = resume
        self.mark = hashlib.sha256(json.dumps([resume.key, model_id, instructions, tools]).encode()).hexdigest()
        work = hashlib.sha256(f"{name}|{resume.key}".encode()).hexdigest()[:16]
        self.folder: Path = safe_path(output_dir() / "runs" / f"run-{int(run_id)}" / "conversations" / work)
        self.turn = 0
        self.kept = 0   # messages on disk already

    def _files(self) -> list[Path]:
        return sorted(self.folder.glob("turn-*.json")) if self.folder.is_dir() else []

    def load(self) -> Optional[list]:
        """The conversation up to its last whole turn, or None when there is none for this same work."""
        try:
            messages: list = []
            for path in self._files():
                data = json.loads(path.read_bytes())
                if data["mark"] != self.mark:
                    self.clear()
                    return None
                messages = messages[:data["from"]] + ModelMessagesTypeAdapter.validate_python(data["messages"])
                self.turn = int(path.stem.split("-")[1])
            if len(messages) < 2 or not isinstance(messages[-1], ModelRequest):
                return None
            return messages
        except Exception as exc:  # noqa: BLE001 - the type only: the error itself may quote the document
            logger.warning("A kept conversation could not be read (%s), so the agent starts afresh.", type(exc).__name__)
            self.clear()
            return None

    def add(self, messages: list) -> None:
        """Keep what this turn added. The first call of a run writes the whole conversation."""
        try:
            new = messages[self.kept:]
            data = {"mark": self.mark, "from": self.kept,
                    "messages": ModelMessagesTypeAdapter.dump_python(new, mode="json")}
            write_bytes_atomic(self.folder / f"turn-{self.turn + 1:04d}.json", json.dumps(data).encode())
            self.turn, self.kept = self.turn + 1, len(messages)
        except Exception as exc:  # noqa: BLE001
            logger.warning("A turn of the conversation could not be kept (%s).", type(exc).__name__)

    def clear(self) -> None:
        try:
            if self.folder.is_dir():
                shutil.rmtree(self.folder)
        except OSError:
            logger.warning("A kept conversation could not be removed.", exc_info=True)
        self.turn = self.kept = 0


def opening(resume: Resume) -> str:
    """The message that takes a conversation up again."""
    return INTERRUPTED + (f"\n\n{resume.standing}" if resume.standing else "")


def tool_names(tools: Any) -> list[str]:
    return sorted(getattr(t, "__name__", None) or getattr(t, "name", "") for t in tools)
