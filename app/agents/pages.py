"""The page tools every agent shares: see a page, look closer, read its
transcription, search the document.

Moved here from the Reader in step 4 so the figures agent uses the same
code. Every tool answers a bad request with plain sentences as its result,
so a refusal costs none of the tool's retries. A deps object needs the
fields of `PageSource`; agents subclass it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from pydantic_ai import BinaryContent, RunContext
from pydantic_ai.messages import ToolCallPart

from app.documents import pdf_viewer
from app.runs.events import clean_note
from app.reading.amounts import amount_key, amounts
from app.reading.content import as_reading, plain_text
from app.utils import file_worker
from app.utils.file_worker import Busy, NotRead

MAX_VIEW = 8
MAX_READ = 6
MAX_HITS = 20
# Allowances, because every tool call in one reply counts as one step and so escapes the step limit. The most any
# of 1,083 recorded agent runs used: 2 questions in a run, 10 pictures in a reply.
MAX_QUESTIONS = 20
MAX_PICTURES = 30


@dataclass
class PageSource:
    run_id: int
    pdf_path: str
    page_count: int
    contents: dict[int, dict]                 # {PDF page: stored content}
    # (event loop, model id, model) that ask_about_page reuses for this agent's questions
    question_model: Any = field(default=None, init=False, repr=False, compare=False)
    questions_asked: int = field(default=0, init=False, repr=False, compare=False)
    # The reply being answered (agent run, step) and the pictures given to it so far.
    pictures_given: tuple[Any, int] = field(default=(None, 0), init=False, repr=False, compare=False)

    # Both allowances are checked and taken with no await between, so calls running side by side cannot both take
    # the last one.
    def take_question(self) -> Optional[str]:
        """Count one page question, or say why there is none left."""
        if self.questions_asked >= MAX_QUESTIONS:
            return (f"You have asked all {MAX_QUESTIONS} page questions this work allows, so look at the page yourself "
                    "with view_pages or zoom_page.")
        self.questions_asked += 1
        return None

    def take_pictures(self, ctx: RunContext["PageSource"], wanted: int) -> Optional[str]:
        """Count `wanted` pictures for the reply being answered, or say why it cannot have them."""
        reply = (ctx.run_id, ctx.run_step)
        given = self.pictures_given[1] if self.pictures_given[0] == reply else 0
        if given + wanted > MAX_PICTURES:
            return (f"One reply can bring in at most {MAX_PICTURES} page pictures and this one has {given}, so look at "
                    "those first and ask for more in your next reply.")
        self.pictures_given = (reply, given + wanted)
        return None

    def carry_on(self, messages: list) -> None:
        """An interrupted conversation is taken up again: the questions it asked still count."""
        self.questions_asked = sum(isinstance(part, ToolCallPart) and part.tool_name == "ask_about_page"
                                   for message in messages for part in message.parts)

    def rotation(self, page: int) -> int:
        return int((self.contents.get(page) or {}).get("rotation") or 0)

    def folio(self, page: int) -> str:
        folio = (self.contents.get(page) or {}).get("folio")
        return f"printed folio {folio}" if folio else "no printed folio"


def bad_pages(deps: PageSource, pages: list[int], limit: int) -> Optional[str]:
    if not pages:
        return "Name at least one page."
    if len(pages) > limit:
        return f"Ask for at most {limit} pages at a time."
    outside = [p for p in pages if not 1 <= p <= deps.page_count]
    if outside:
        return f"Page {outside[0]} is outside the document, which has {deps.page_count} pages."
    return None


def _not_drawn(page: int) -> str:
    return f"PDF page {page} could not be drawn, so read its transcription with read_pages instead."


async def view_pages(ctx: RunContext[PageSource], pages: list[int], note: Optional[str] = None) -> Any:
    """See whole pages as pictures, turned upright. At most 8 PDF pages per call.
    `note`: one plain sentence for the person following the run: what you are doing and why."""
    deps = ctx.deps
    problem = bad_pages(deps, pages, MAX_VIEW) or deps.take_pictures(ctx, len(set(pages)))
    if problem:
        return problem
    out: list[Any] = []
    for page in dict.fromkeys(pages):
        # Keep full uncut margins here so fractional coordinates passed to zoom_page match this picture.
        try:
            jpg = await file_worker.in_thread(
                pdf_viewer.render_page_jpeg, deps.pdf_path, page, rotate=deps.rotation(page), trim=False
            )
        except (NotRead, Busy):
            out.append(_not_drawn(page))
            continue
        out += [f"PDF page {page} ({deps.folio(page)}):", BinaryContent(jpg, media_type="image/jpeg",
                                                                       vendor_metadata={"detail": "high"})]
    return out


async def zoom_page(ctx: RunContext[PageSource], page: int, left: float, top: float, right: float,
                    bottom: float, note: Optional[str] = None) -> Any:
    """See part of a page closely. The region is fractions (0 to 1) of the upright page:
    left, top, right, bottom, for example 0, 0.5, 1, 1 for the lower half.
    `note`: one plain sentence for the person following the run: what you are doing and why."""
    deps = ctx.deps
    problem = bad_pages(deps, [page], 1)
    if problem:
        return problem
    try:
        clip = pdf_viewer.validate_clip((left, top, right, bottom))
    except pdf_viewer.BadClip:
        return "Give the region as four page fractions from 0 to 1, with left below right and top below bottom."
    spent = deps.take_pictures(ctx, 1)
    if spent:
        return spent
    try:
        jpg = await file_worker.in_thread(pdf_viewer.render_page_jpeg, deps.pdf_path, page, clip=clip,
                                      rotate=deps.rotation(page))
    except (NotRead, Busy):
        return _not_drawn(page)
    return [f"PDF page {page}, region {left:g}-{right:g} across, {top:g}-{bottom:g} down:",
            BinaryContent(jpg, media_type="image/jpeg", vendor_metadata={"detail": "high"})]


def read_pages(ctx: RunContext[PageSource], pages: list[int], note: Optional[str] = None) -> str:
    """Read the transcription of up to 6 PDF pages: headings marked #, tables as HTML,
    uncertain words listed. For a PDF, the page picture is the authority when they differ.
    `note`: one plain sentence for the person following the run: what you are doing and why."""
    deps = ctx.deps
    problem = bad_pages(deps, pages, MAX_READ)
    if problem:
        return problem
    parts = []
    for page in dict.fromkeys(pages):
        content = deps.contents.get(page)
        if content is None:
            parts.append(f"=== PDF page {page}: not transcribed; view the page to read it.")
        elif content.get("blank"):
            parts.append(f"=== PDF page {page}: blank.")
        else:
            parts.append(f"=== PDF page {page} ({deps.folio(page)}, {content.get('kind')}):\n{as_reading(content)}")
    return "\n\n".join(parts)


def _found_at(flat: str, needle: str, key: Optional[str]) -> int:
    """Where `needle` is printed on the page, or -1. A number matches whole amounts first, so 200 does not
    find 45,200; text such as a date (31.12.2021) holds no whole amount, so the number as printed, with no
    digit or thousands comma touching it, is the fallback."""
    if key is None:
        return flat.lower().find(needle)
    at = next((at for at, printed in amounts(flat) if amount_key(printed) == key), -1)
    if at < 0:
        match = re.search(rf"(?<![\d,]){re.escape(needle)}(?![\d]|,\d)", flat)
        at = match.start() if match else -1
    return at


def search_pages(ctx: RunContext[PageSource], text: str = "", unsure: bool = False,
                 note: Optional[str] = None) -> str:
    """Find words or an amount across every page's transcription, ignoring case. An amount matches however
    it is printed: 45200 finds 45,200, (45,200) and -45,200. unsure=True keeps only pages whose transcription
    lists readings it was unsure of; with no text it lists them all. A hit says where to look; read or view
    the page before relying on it.
    `note`: one plain sentence for the person following the run: what you are doing and why."""
    deps = ctx.deps
    needle = " ".join(text.split()).lower()
    key = amount_key(needle)
    if (not needle and not unsure) or (len(needle) == 1 and key is None):
        return "Search for at least two characters, or a number."
    pages = [(page, content) for page, content in sorted(deps.contents.items())
             if not unsure or content.get("uncertain")]
    hits = []
    for page, content in pages:
        where = f"- PDF page {page} ({deps.folio(page)}, {content.get('kind')}): "
        if not needle:
            hits.append(where + "unsure of " + "; ".join(str(u.get("seen")) for u in content["uncertain"][:4]))
            continue
        flat = " ".join(plain_text(content).split())
        at = _found_at(flat, needle, key)
        if at >= 0:
            hits.append(where + f"...{flat[max(0, at - 80): at + len(needle) + 80]}...")
    if not hits:
        return ("No page's transcription lists a reading it was unsure of." if not needle else
                f"No transcription holds {text!r}. Scans can be misread, so try another wording or view the pages.")
    what = repr(text) if needle else "readings they were unsure of"
    more = f"\n({len(hits) - MAX_HITS} more pages hold it.)" if len(hits) > MAX_HITS else ""
    return f"{len(hits)} page(s) hold {what}:\n" + "\n".join(hits[:MAX_HITS]) + more


PAGE_TOOLS = (view_pages, zoom_page, read_pages, search_pages)
# Their calls are visible activity rows ("looked"), with the pages they name and the agent's note;
# ask_about_page (app/agents/page_question.py) joins them.
LOOKING = frozenset(t.__name__ for t in PAGE_TOOLS) | {"ask_about_page"}


def looked_row(part: Any) -> tuple[str, list[int]]:
    """The visible activity row of a page tool's call: the agent's note (or a plain default) and its pages."""
    try:
        args = part.args_as_dict()
    except Exception:  # noqa: BLE001 - an unreadable argument names no page
        args = {}
    pages = args.get("pages")
    pages = sorted({p for p in (pages if isinstance(pages, list) else [args.get("page")]) if type(p) is int})
    said = (f"Looked at page{'s' if len(pages) > 1 else ''} {', '.join(map(str, pages))}." if pages
            else "Searched the pages.")
    return clean_note(args.get("note")) or said, pages
