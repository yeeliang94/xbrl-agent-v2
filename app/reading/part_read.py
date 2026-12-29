"""Catch a page read only in part, and read it once more.

A model sometimes answers with a page's heading and nothing under it. The answer is well formed, so nothing else
notices, and the words are lost to every later step. The picture shows it: a page with far more print than its
reading has letters was not read whole. Such a page is read again, afresh, since a model told to correct a short
answer tends to repeat it. The fuller reading is kept. One still far short is marked `part_read`: the agents are
told to view the page, and a note on it goes to For review.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from pydantic_ai import capture_run_messages

from app.documents import pdf_viewer
from app.reading.content import letters, letters_read
from app.utils import file_worker
from app.utils.masking import mask

logger = logging.getLogger(__name__)

# A scan is part read when its blocks hold under this many letters per mark of print (`pdf_viewer.print_marks`).
# Measured over 2,073 readings of 141 scanned pages: whole pages hold 0.033 to 0.1, part-read ones under 0.009.
LETTERS_PER_MARK = 0.02
# Below this much print (about 200 letters) a page is too short to judge.
MIN_MARKS = 3000
# A page whose PDF carries its own text (typed, or a scan with its words laid under it) is judged against that too:
# under this share of its letters is part read. The text is only a floor, since a stamp's words may be all of it.
TEXT_SHARE = 0.5
MIN_LETTERS = 200

READ_AGAIN = ("\n\nAn earlier reading of this page left out most of what is printed on it. Transcribe the whole page, "
              "from the first line to the last.")


def is_part_read(content: dict, marks: int, own_text: str = "") -> bool:
    printed = letters(own_text)
    if printed >= MIN_LETTERS:
        around = letters(" ".join(content.get("running_text") or []))   # the PDF's text holds the banners too
        if letters_read(content) + around < printed * TEXT_SHARE:
            return True
    return marks >= MIN_MARKS and letters_read(content) < marks * LETTERS_PER_MARK


async def read_whole(agent: Any, prompt: list, pdf_path: str, page: int, content: dict, run_id: Optional[int],
                     kept: list, *, own_text: str = "", timeout: float) -> tuple[dict, Optional[str]]:
    """The page's content, and why a second reading failed, if it did. `prompt` is the first reading's words and
    picture; the second reading's messages go into `kept`. Only a cancellation is raised."""
    try:
        marks = await file_worker.in_thread(pdf_viewer.print_marks, pdf_path, page)
    except Exception as exc:  # noqa: BLE001 - a page that cannot be measured keeps its reading
        logger.warning("Run %s page %s: its print could not be measured (%s).", run_id, page, type(exc).__name__)
        marks = 0
    if not is_part_read(content, marks, own_text):
        return content, None
    logger.warning("Run %s page %s: only part of the page was read; reading it again.", run_id, page)
    error = None
    header, picture = prompt
    with capture_run_messages() as messages:   # its own context: the page's keeps only the first reading
        try:
            run = await asyncio.wait_for(agent.run([header + READ_AGAIN, picture]), timeout=timeout)
            content = max(content, run.output.model_dump(), key=letters_read)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the first reading stands on its own
            error = mask(f"{type(exc).__name__}: {exc}")
            logger.warning("Run %s page %s: the second reading failed (%s).", run_id, page, type(exc).__name__)
        finally:
            kept.extend(messages)
    if is_part_read(content, marks, own_text):
        content["part_read"] = True
        logger.warning("Run %s page %s: still only part of the page was read.", run_id, page)
    return content, error
