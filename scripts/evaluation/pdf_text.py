"""The words a report prints, from the PDF's own text, and where each note sits.

Only a digital page has text of its own. A scanned page has none, and what the
app read from its picture is not independent of the app, so it is never used
here: such a note is checked against the person's workbook instead.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Optional

import pymupdf

from app.documents.pdf_check import inspect_pdf
from evaluation.cases import Note
from evaluation.text_match import Unit, is_figure, is_figure_cell, words

EDGE = 5                # printed lines from the top or bottom of a page that may be a running header or footer
REPEATED = 3            # printed near the edge of this many pages: a header or footer
_HEADING = re.compile(r"^(?:note\s+)?(\d{1,2})\s*[.:]?\s+([A-Z][^\d]{2,90})$", re.I)
_NUMBER_ALONE = re.compile(r"(?:note\s+)?\d{1,2}\s*[.:]?", re.I)
WRAPPED = 3             # printed lines a heading may be broken over
_YEAR = re.compile(r"(?:19|20)\d\d")
_UNIT = re.compile(r"\(?(?:(?:rm|usd|sgd)?['’]?(?:000(?:,000)?|mil(?:lion)?)?|units?|shares|%)\)?", re.I)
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
    """The page's printed lines, top first: words whose heights overlap, left to right. A blank in a column of amounts
    becomes a dash, as in `text_match.table_units`."""
    rows: list[list] = []
    for w in sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        middle = (w[1] + w[3]) / 2
        if rows and rows[-1][0][1] <= middle <= rows[-1][0][3]:
            rows[-1].append(w)
        else:
            rows.append([w])
    out, columns = [], []
    for row in (sorted(row, key=lambda w: w[0]) for row in rows):
        columns, blanks = _columns(row, columns)
        out.append(" ".join(w[4] for w in sorted([*row, *((x, 0, x, 0, "-") for x in blanks)], key=lambda w: w[0])))
    return out


def _columns(row: list, columns: list[tuple[float, float]]) -> tuple[list[tuple[float, float]], list[float]]:
    """(the columns of amounts from this line on, where this line leaves one blank). A line of years starts a new
    table; a sentence, which runs across the columns, ends one. A line of units ("RM RM") changes nothing."""
    head = row[1:] if row[0][4].lower() == "note" else row
    if all(_YEAR.fullmatch(w[4]) or _UNIT.fullmatch(w[4]) for w in head):
        years: list[tuple[float, float]] = []
        for w in head:     # "2025 RM 2024 RM": each unit belongs to the year before it
            if _YEAR.fullmatch(w[4]):
                years.append((w[0], w[2]))
            elif years:
                years[-1] = years[-1][0], w[2]
        return (years if len(years) > 1 else [] if years else columns), []
    first = len(row)       # the line's amounts: figures at its end, each standing well apart from what is before it
    while first and is_figure_cell(row[first - 1][4]) and not row[first - 1][4].endswith((".", ",", ";")) and (
            first == 1 or row[first - 1][0] - row[first - 2][2] > row[first - 1][3] - row[first - 1][1]):
        first -= 1
    label, amounts = row[:first], row[first:]
    if len(amounts) == 1 and _YEAR.fullmatch(amounts[0][4]):      # a sentence that ends in a year
        return columns, []

    def crosses(column: tuple[float, float], words_: list) -> bool:
        return any(w[0] < column[1] and w[2] > column[0] for w in words_)
    if amounts and all(_YEAR.fullmatch(w[4]) for w in amounts):
        return [(w[0], w[2]) for w in amounts], []
    if any(crosses(((c[0] + c[1]) / 2, c[1]), label) for c in columns):     # a long label may touch a column's edge
        columns = []
    if columns:            # what stands before the first column is a note's number
        amounts = [w for w in amounts if w[2] > columns[0][0]]
    # A small amount set to the right may stand just past years set in the middle: a line's height away is still that
    # column, unless another amount is in it. A column is as wide as the widest amount seen in it.
    for w in amounts:
        near = [c for c in columns if crosses(c, [w])] or [
            c for c in columns if max(c[0] - w[2], w[0] - c[1]) < w[3] - w[1] and not crosses(c, amounts)]
        if len(near) == 1:
            columns = [(min(c[0], w[0]), max(c[1], w[2])) if c == near[0] else c for c in columns]
    own = [(w[0], w[2]) for w in amounts]
    fresh = [span for span, w in zip(own, amounts) if not any(crosses(c, [w]) for c in columns)]
    if fresh and len(own) > 1:     # a line that fills some of the same columns and others adds to the ones known
        columns = sorted([*columns, *fresh]) if len(fresh) < len(own) else own
    elif fresh or not own:
        return columns, []
    return columns, [c[0] for c in columns if not crosses(c, amounts)]


def _edge_keys(line: str, page: int) -> set[str]:
    """The names a running header or footer is counted under: its own words, and the same with one number read as a
    page number. Other numbers must be the same on every page, or a table's rows ("Cash at bank 100 200") would
    look like one header."""
    said = " ".join(line.lower().split())
    return {said} | {f"{said[:n.start()]}#{int(n.group()) - page}{said[n.end():]}"
                     for n in re.finditer(r"(?<![\d,.])\d{1,3}(?![\d,.])", said)}


def _without_edges(found: list[Page]) -> list[Page]:
    """Running headers, footers and page numbers are left out: no note holds them. A note's heading may be printed
    again on each of its pages: its first place is kept, where the note starts."""
    headings: set[str] = set()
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
                if line in headings or not heading_of(line) or seen[" ".join(line.lower().split())] < REPEATED:
                    continue
            if heading_of(line):
                headings.add(line)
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
    seen = [(number, title, page.number) for page in found for line in _headed(page.lines)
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


def _headed(lines: list[str]) -> list[str]:
    """The lines, with a number printed alone read together with the title under it."""
    return [f"{line} {after}" if _NUMBER_ALONE.fullmatch(line) else line for line, after in zip(lines, [*lines[1:], ""])]


def _start(stream: list[tuple[int, str, bool]], note: Note) -> Optional[tuple[int, int]]:
    """(where the note's heading is, how many lines it takes). A title a person has reworded is still found by its
    number, when one heading on the page has that number and shares a word with it."""
    page = [i for i, (number, *_) in enumerate(stream) if number == note.first_page]
    for size in range(1, WRAPPED + 1):
        for i in page:
            if starts_note(" ".join(line for _, line, _ in stream[i:i + size]), note):
                return i, size
    title = {w for w in words(note.title) if len(w) > 3}
    same = [i for i in page if (h := heading_of(stream[i][1])) and [str(h[0])] == _said(note.number) and title & set(words(h[1]))]
    return (same[0], 1) if len(same) == 1 else None


def without_heading(found: list[Page], notes: list[Note]) -> list[str]:
    """The numbers of the notes whose heading is not on the typed page given for them, so their text cannot be told
    from the next note's."""
    typed, sources = {p.number for p in found if p.has_text}, note_units(found, notes)
    return [n.number for i, n in enumerate(notes) if sources[i] is None
            and all(p in typed for p in range(n.first_page, n.last_page + 1))]


def _stream(found: list[Page]) -> list[tuple[int, str, bool]]:
    return [(page.number, line, i in page.unsure) for page in found for i, line in enumerate(page.lines)]


def as_printed(found: list[Page], notes: list[Note]) -> list[Note]:
    """The notes under the titles the report prints. A person may have reworded one in the list, and the app, which
    copies the report, must not be marked down for it."""
    stream, out = _stream(found), []
    for note in notes:
        start = _start(stream, note)
        line = stream[start[0]][1] if start else ""
        reworded = start and start[1] == 1 and not starts_note(line, note) and heading_of(line)
        out.append(replace(note, title=reworded[1]) if reworded else note)
    return out


def note_units(found: list[Page], notes: list[Note]) -> dict[int, Optional[list[Unit]]]:
    """Each note's printed lines, by its place in `notes`: from its heading to the next note's. None when a page
    of it has no text of its own, or its heading is not found."""
    stream, notes = _stream(found), as_printed(found, notes)
    has_text = {p.number: p.has_text for p in found}
    heads = [_start(stream, note) for note in notes]
    starts = [head[0] if head else None for head in heads]
    out: dict[int, Optional[list[Unit]]] = {}
    for n, note in enumerate(notes):
        start = starts[n]
        if start is None or not all(has_text.get(p) for p in range(note.first_page, note.last_page + 1)):
            out[n] = None
            continue
        later = [s for s in starts if s is not None and s > start]
        end = min([*later, next((i for i, (p, *_) in enumerate(stream) if p > note.last_page), len(stream))])
        size = heads[n][1]
        rest = _after_heading(" ".join(line for _, line, _ in stream[start:start + size]), note)
        out[n] = [*([Unit(rest, page=stream[start][0])] if rest else []),
                  *(Unit(line, page=page, optional=unsure) for page, line, unsure in stream[start + size:end]
                    if not _again(line, note))]
    return out


def starts_note(line: str, note: Note) -> bool:
    said, title, number = _said(line), words(note.title), _said(note.number)
    return bool(title) and said[:len(number) + len(title)] == [*number, *title]


def _said(text: str) -> list[str]:
    """The words, without the "Note" some reports print before the number."""
    said = words(text)
    return said[1:] if said[:1] == ["note"] and len(said) > 1 else said


def _after_heading(line: str, note: Note) -> str:
    """What else is printed on the heading's own line, such as a table's years."""
    said = line.split()
    size = next((i for i in range(1, len(said) + 1) if starts_note(" ".join(said[:i]), note)), len(said))
    rest = " ".join(said[size:])
    return "" if _CONTINUED.fullmatch(rest) else rest


def is_heading(line: str, note: Note) -> bool:
    """Whether the line is the note's heading and nothing more."""
    return starts_note(line, note) and not _after_heading(line, note)


def _again(line: str, note: Note) -> bool:
    """The heading printed again at the top of the next page: "5. Receivables (continued)"."""
    return starts_note(line, note) and bool(_CONTINUED.search(line))
