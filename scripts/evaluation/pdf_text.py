"""The words a report prints, from the PDF's own text, and where each note sits.

Only a digital page has text of its own. A scanned page has none, and what the
app read from its picture is not independent of the app, so it is never used
here: such a note is checked against the person's workbook instead.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

import pymupdf

from app.documents.pdf_check import inspect_pdf
from evaluation.cases import Note
from evaluation.text_match import Unit, is_figure, words

EDGE = 5                # printed lines from the top or bottom of a page that may be a running header or footer
REPEATED = 3            # printed near the edge of this many pages: a header or footer
_HEADING = re.compile(r"^(\d{1,2})\s*\.?\s+([A-Za-z][^\d]{2,90})$")
_PAGE_NUMBER = re.compile(r"[\s\-–]*(?:page\s*)?\d{1,3}[\s\-–]*", re.I)
# What follows the notes in a Malaysian report. The last note ends before it.
_AFTER_NOTES = re.compile(r"statement by directors|statutory declaration|independent auditors'? report|directors' statement", re.I)
_CONTINUED = re.compile(r"\(?\bcont(?:inued|'?d|\.)?\)?\.?\s*$", re.I)


@dataclass
class Page:
    number: int
    lines: list[str]                                       # without running headers, footers and page numbers
    has_text: bool
    printed: list[str] = field(default_factory=list)       # every line
    unsure: set[int] = field(default_factory=set)          # places in `lines` of what may be a header or a table's


def pages(path: Path) -> list[Page]:
    data = path.read_bytes()
    facts = inspect_pdf(data)
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        found = [Page(f.page, _lines(doc[f.page - 1]) if f.has_text_layer else [], f.has_text_layer) for f in facts]
    return _without_edges(found)


def _lines(page) -> list[str]:
    """The page's printed lines, top first: words whose heights overlap, left to right."""
    rows: list[list] = []
    for w in sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        middle = (w[1] + w[3]) / 2
        if rows and rows[-1][0][1] <= middle <= rows[-1][0][3]:
            rows[-1].append(w)
        else:
            rows.append([w])
    return [" ".join(w[4] for w in sorted(row, key=lambda w: w[0])) for row in rows]


def _edge_keys(line: str, page: int) -> set[str]:
    """The names a running header or footer is counted under: its own words, and the same with one number read as a
    page number. Other numbers must be the same on every page, or a table's rows ("Cash at bank 100 200") would
    look like one header."""
    said = " ".join(line.lower().split())
    return {said} | {f"{said[:n.start()]}#{int(n.group()) - page}{said[n.end():]}"
                     for n in re.finditer(r"(?<![\d,.])\d{1,3}(?![\d,.])", said)}


def _without_edges(found: list[Page]) -> list[Page]:
    """Running headers, footers and page numbers are left out: no note holds them."""
    seen, placed = Counter(), Counter()
    for page in found:
        page.printed = page.lines
        seen.update({key for line in (*page.lines[:EDGE], *page.lines[-EDGE:]) for key in _edge_keys(line, page.number)})
        placed.update((i, line) for i, line in _outermost(page.lines))
    for page in found:
        last = len(page.lines) - EDGE
        twice = {i % len(page.lines) for i, line in _outermost(page.lines) if placed[i, line] > 1}
        kept = []
        for i, line in enumerate(page.lines):
            if (i < EDGE or i >= last) and (_PAGE_NUMBER.fullmatch(line) or _is_words(line)
                                         and max(seen[k] for k in _edge_keys(line, page.number)) >= REPEATED):
                continue
            if i in twice and _is_words(line):
                page.unsure.add(len(kept))
            kept.append(line)
        page.lines = kept
    return found


def _outermost(lines: list[str]) -> list[tuple[int, str]]:
    """The first lines and the last, by place from their edge. The same words in the same place on two pages may be a
    header in a short report, or the headings of a table that runs on."""
    top = [(i, line) for i, line in enumerate(lines[:3])]
    return top + [(-i, lines[-i]) for i in range(1, min(3, len(lines) - len(top) + 1))]


def _is_words(line: str) -> bool:
    """A running header says something. "2025 RM 2024 RM" at the top of many pages is a table's column heading, and a
    line that ends in two amounts is a table's row. A year and a page number are not amounts."""
    said = words(line)
    if len(said) > 2 and all(is_figure(w) and not re.fullmatch(r"(?:19|20)\d\d", w) for w in said[-2:]):
        return False
    return sum(len(w) > 2 and w.isalpha() and w.lower() != "note" for w in line.split()) >= 2


def heading_of(line: str) -> Optional[tuple[int, str, bool]]:
    """(number, title, continued) when a printed line reads like a note's heading."""
    found = _HEADING.match(" ".join(line.split()))
    if not found:
        return None
    title = _CONTINUED.sub("", found.group(2)).strip(" -–:")
    if not title or title.endswith((".", ",", ";")) or not title[0].isupper():
        return None
    return int(found.group(1)), title, bool(_CONTINUED.search(found.group(2)))


def draft_notes(found: Iterable[Page]) -> list[Note]:
    """The numbered notes a digital report prints, for a person to correct. The longest run of rising numbers
    is taken, so a numbered list inside a note does not break it."""
    seen = [(number, title, page.number) for page in found for line in page.lines
            if (h := heading_of(line)) and not h[2] for number, title in [h[:2]]]
    best: list[list[tuple[int, str, int]]] = []
    for item in seen:
        before = max((chain for chain in best if 0 < item[0] - chain[-1][0] <= 2), key=len, default=[])
        best.append([*before, item])
    chain = max((c for c in best if c[0][0] <= 2), key=len, default=[])
    if len(chain) < 3:
        return []
    after = next((p.number for p in found if p.number > chain[-1][2] and any(
        _AFTER_NOTES.search(line.replace("’", "'")) for line in p.printed[:EDGE])), None)
    last_page = after - 1 if after else max(p.number for p in found)
    ends = [n[2] for n in chain[1:]] + [last_page]
    return [Note(str(n), title, page, max(page, end)) for (n, title, page), end in zip(chain, ends)]


def note_units(found: list[Page], notes: list[Note]) -> dict[int, Optional[list[Unit]]]:
    """Each note's printed lines, by its place in `notes`: from its heading to the next note's. None when a page
    of it has no text of its own, or its heading is not found."""
    stream = [(page.number, line, i in page.unsure) for page in found for i, line in enumerate(page.lines)]
    has_text = {p.number: p.has_text for p in found}
    starts: list[Optional[int]] = [next((i for i, (page, line, _) in enumerate(stream)
                                         if page == note.first_page and starts_note(line, note)), None) for note in notes]
    out: dict[int, Optional[list[Unit]]] = {}
    for n, note in enumerate(notes):
        start = starts[n]
        if start is None or not all(has_text.get(p) for p in range(note.first_page, note.last_page + 1)):
            out[n] = None
            continue
        later = [s for s in starts if s is not None and s > start]
        end = min([*later, next((i for i, (p, *_) in enumerate(stream) if p > note.last_page), len(stream))])
        rest = _after_heading(stream[start][1], note)
        out[n] = [*([Unit(rest, page=stream[start][0])] if rest else []),
                  *(Unit(line, page=page, optional=unsure) for page, line, unsure in stream[start + 1:end]
                    if not _again(line, note))]
    return out


def starts_note(line: str, note: Note) -> bool:
    said, title = words(line), words(note.title)
    number = words(note.number)
    return bool(title) and said[:len(number) + len(title)] == [*number, *title]


def _after_heading(line: str, note: Note) -> str:
    """What else is printed on the heading's own line, such as a table's years."""
    said = line.split()
    size = next(i for i in range(1, len(said) + 1) if starts_note(" ".join(said[:i]), note))
    rest = " ".join(said[size:])
    return "" if _CONTINUED.fullmatch(rest) else rest


def _again(line: str, note: Note) -> bool:
    """The heading printed again at the top of the next page: "5. Receivables (continued)"."""
    return starts_note(line, note) and bool(_CONTINUED.search(line))
