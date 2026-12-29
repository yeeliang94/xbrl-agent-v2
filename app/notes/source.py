"""A note's source blocks on the run's pages, for the notes agent.

A block is named by its id, `p<page>b<index>` (the note store's own ids,
`app/notes/copy.block_id`). A note's source runs from its printed heading,
across its pages, on to the next note heading of the confirmed notes list,
reading past the page range set at setup (v1 lesson: notes ran on past the
expected pages). The agent sees every block and judges the end itself; this
is where to start reading, never a limit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

from app.notes.copy import block_id, table_grid

# The label printed before a heading's words: "12.", "3.2.1", "12(b)", "Note 5:", "(a)", "C.". Not the "U." of "U.S.".
_LABEL = re.compile(r"^\s*(?:note\s+)?(?:(\d+(?:\.\d+)*(?:[a-z]|\s?\([a-z]\))?)(?:[.):\s]+|$)"
                    r"|\(?([a-z]|[ivx]+)(?:\)[.)]*\s*|\.+(?:\s+|$)))", re.I)
_CONTINUED = re.compile(r" (?:continued|contd|cont d|cont)$")
_REF = re.compile(r"^p(\d+)b(\d+)$")
MAX_BLOCKS = 80
MAX_TEXT = 400


@dataclass(frozen=True)
class Block:
    page: int
    index: int
    data: dict

    @property
    def id(self) -> str:
        return block_id(self.page, self.index)


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def _label(text: str) -> tuple[str, str]:
    """A heading's printed label ("" when it has none) and the words after it."""
    m = _LABEL.match(text or "")
    return (_bare(m.group(1) or m.group(2)), text[m.end():]) if m else ("", text or "")


def _bare(number: str) -> str:
    """"12 (b)" and "12(b)" are the same number."""
    return re.sub(r"[()\s]", "", plain_number(number))


def plain_number(number: str) -> str:
    return (number or "").strip().lower().rstrip(".")


def _named(block: dict, note: dict) -> tuple[bool, bool]:
    """Whether a heading (or a short first line) prints this note's number, and whether it prints its title. The
    title counts only when it is the whole heading and no other number stands before it: "Amount due from related
    parties" is not the note "Related parties", nor is "12.4 Leases" the note "5 Leases"."""
    text, kind = block.get("text") or "", block.get("type")
    if kind not in ("heading", "paragraph") or kind == "paragraph" and len(text) > 120:
        return False, False
    number, title = _bare(note.get("number", "")), _words(note.get("title", ""))
    label, rest = _label(text)
    said = _CONTINUED.sub("", _words(rest))
    return (bool(number) and label == number,
            bool(title) and (kind == "heading" and (not number or not label) or bool(number) and label == number)
            and said in (title, f"{number} {title}"))


def starts_note(block: dict, note: dict) -> bool:
    """A heading (or a short first line) printed as this note's heading: its number, or its title."""
    return any(_named(block, note))


def _continued(block: dict) -> bool:
    return block.get("type") == "heading" and bool(_CONTINUED.search(_words(block.get("text", ""))))


def reading_order(contents: dict[int, dict], first: int, last: int) -> list[Block]:
    out = []
    for page in range(first, last + 1):
        for i, b in enumerate((contents.get(page) or {}).get("blocks", [])):
            out.append(Block(page, i, b))
    return out


def starts(contents: dict[int, dict], notes: list[dict]) -> list[Optional[tuple[int, int]]]:
    """Where each listed note's own heading stands, as (page, index), or None when no page prints it plainly.
    Number and title together are that heading, best on its listed pages. One alone counts only on its first
    listed page and as a heading, since a sub-heading or a numbered point often repeats another note's title or
    number. So does a line of text far from those pages, such as a list of the notes. When both
    together stand only on a later page, its title on the first one goes before them: they are its heading again."""
    first = min((n["first_page"] for n in notes), default=0)
    lines = [b for b in reading_order(contents, first, max(contents, default=0))
             if b.data.get("type") in ("heading", "paragraph") and not _continued(b.data)]
    out: list[Optional[tuple[int, int]]] = []
    for note in notes:
        if note.get("opening"):   # found by where it stands, not by a heading
            out.append(tuple(note["opening"]))
            continue
        best = title = None
        for b in lines:
            named = _named(b.data, note)
            if not any(named) or not all(named) and (b.page, b.data["type"]) != (note["first_page"], "heading"):
                continue
            if b.data["type"] != "heading" and not note["first_page"] - 1 <= b.page <= note["last_page"] + 1:
                continue
            if named[1] and b.page == note["first_page"] and b.data["type"] == "heading":
                title = title or (b.page, b.index)
            rank = (not all(named), not note["first_page"] <= b.page <= note["last_page"], b.page, b.index)
            best = min(best or rank, rank)
        out.append(title if title and best[2] > note["first_page"] else best[2:] if best else None)
    return out


OPENING_TITLE = "Text before the first note"


def with_opening(contents: dict[int, dict], notes: list[dict]) -> list[dict]:
    """The notes list, led by the words the notes print before the first listed note, when there are any.

    A report often opens its notes with a paragraph on the company itself, with no number or heading. The list is
    made from headings, so those words were in no note: nothing asked where they belong, and the required
    corporate information field was reported missing in 17 of 30 saved Haiku filings of one report (29 December
    2026). As an entry of the list they are shown, placed and accounted for like any note."""
    at = starts(contents, notes)
    first = min((a for a in at if a), default=None)
    # A listed note whose heading was not found may hold these words itself.
    if first is None or any(a is None and n["first_page"] <= first[0] for a, n in zip(at, notes)):
        return notes
    headers, before = page_headers(contents), []
    for page in range(first[0], 0, -1):
        if (contents.get(page) or {}).get("kind") != "notes":
            break
        before[:0] = [b for b in reading_order(contents, page, page) if (page, b.index) < first and b.id not in headers]
    named = _words((contents[before[0].page] or {}).get("title", "")) if before else ""
    title = [i for i, b in enumerate(before) if named and b.page == before[0].page
             and _words(b.data.get("text", "")) == named]
    before = before[max(title, default=-1) + 1:]   # the letterhead and the page's own title stand above the words
    if not any(b.data.get("type") != "heading" for b in before):
        return notes
    return [{"number": "", "title": OPENING_TITLE, "first_page": before[0].page, "last_page": before[-1].page,
             "opening": (before[0].page, before[0].index)}, *notes]


def note_spans(contents: dict[int, dict], notes: list[dict], page_count: int) -> list[list[Block]]:
    """Each listed note's blocks, from its heading to the next listed note's heading. A note whose heading is not
    found starts at the top of its first page. So does one whose heading is found on a later page, unless that
    first page belongs to another listed note: the words before it would be lost otherwise."""
    found = starts(contents, notes)
    out = []
    for i, note in enumerate(notes):
        first = note["first_page"]
        start = found[i] or (first, 0)
        if start[0] > first and not any(n is not note and n["first_page"] <= first <= n["last_page"] for n in notes):
            start = (first, 0)
        ends = [s for j, s in enumerate(found) if j != i and s and s > start]
        stop_page = max([note["last_page"] + 1] + [n["first_page"] for n in notes[i + 1:i + 2]])
        out.append([b for b in reading_order(contents, start[0], min(page_count, stop_page))
                    if start <= (b.page, b.index) and all((b.page, b.index) < e for e in ends)])
    return out


def shown(span: list[Block], note: dict) -> list[Block]:
    """What the agent is shown of a note: all of its listed pages, and past them no more than MAX_BLOCKS in all."""
    return [b for i, b in enumerate(span) if i < MAX_BLOCKS or b.page <= note["last_page"]]


def short(text: str, limit: int = MAX_TEXT) -> str:
    """The words, or their start with a plain statement that the rest is there. A bare "…" was reported to people
    as text cut off in the filing, on 9 paragraphs of two complete reports (GPT-6 Luna, 29 December 2026)."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else f"{text[:limit]} [the first {limit} of {len(text)} characters]"


def describe(block: Block) -> list[str]:
    """One block as the agent sees it: its id, kind and words; a table row by row, numbered from 1."""
    data = block.data
    kind = data.get("type")
    if kind in ("heading", "paragraph"):
        return [f"{block.id} {kind}: {short(data.get('text', ''))}"]
    if kind == "list":
        items = data.get("items", [])
        return [f"{block.id} list of {len(items)} item(s):"] + [f"    - {short(i)}" for i in items]
    if kind == "table":
        grid = table_grid(data.get("html", ""))
        width = len(grid.rows[0]) if grid.rows else 0
        lines = [f"{block.id} table, {len(grid.rows)} rows x {width} columns:"]
        for n, row in enumerate(grid.rows, 1):
            lines.append(f"    row {n}: " + " | ".join(short(c) or "·" for c in row))
        return lines
    return [f"{block.id} {kind}"]


def parse_refs(refs: list[str], contents: dict[int, dict]) -> tuple[list[tuple[int, int]], Optional[str]]:
    """Block ids, or ranges "p23b2-p24b1" in reading order, as (page, index) pairs; or a refusal."""
    out: list[tuple[int, int]] = []
    for ref in refs:
        parts = [p.strip().lower() for p in str(ref).split("-")]
        if len(parts) > 2 or not all(_REF.match(p) for p in parts):
            return [], f"{ref!r} is not a block id; use ids such as p23b4, or a range such as p23b4-p24b2."
        ends = [tuple(int(x) for x in _REF.match(p).groups()) for p in parts]
        if len(ends) == 1:
            out.append(ends[0])
            continue
        (p1, b1), (p2, b2) = ends
        if (p2, b2) < (p1, b1):
            return [], f"The range {ref} runs backwards; give its first block first."
        for block in reading_order(contents, p1, p2):
            if (p1, b1) <= (block.page, block.index) <= (p2, b2):
                out.append((block.page, block.index))
    return list(dict.fromkeys(out)), None


def unread(contents: dict[int, dict], note: dict, used: Iterable[int] = ()) -> list[int]:
    """The note's listed pages, and any others its placed words are `used` from, that the Reader could not read, or
    read only in part. A blank page was read, so it is not one of them."""
    return [p for p in sorted({*range(note["first_page"], note["last_page"] + 1), *used})
            if p not in contents or (contents[p] or {}).get("part_read")]


def page_headers(contents: dict[int, dict]) -> set[str]:
    """The ids of the blocks that are the page's own header or number, not a note's words: what the page prints as
    its folio, what the Reader noted as running text, and a line near the top of at least a third of the pages."""
    running = {_words(x) for c in contents.values() for x in (c or {}).get("running_text") or []}
    tops: dict[str, set[int]] = {}
    words: dict[tuple[int, int], str] = {}
    out = set()
    for page, content in contents.items():
        folio = " ".join(str((content or {}).get("folio") or "").split())
        for i, b in enumerate((content or {}).get("blocks", [])):
            if b.get("type") not in ("heading", "paragraph"):
                continue
            text = " ".join((b.get("text") or "").split())
            said = _words(text)
            if folio and text == folio or said and said in running:
                out.add(block_id(page, i))
            elif said and i < 5:
                words[page, i] = said
                tops.setdefault(said, set()).add(page)
    often = max(3, len(contents) / 3)
    return out | {block_id(*at) for at, said in words.items() if len(tops[said]) >= often}


def unplaced(span: list[Block], own: set[str], held: set[str], note: dict,
             headers: set[str]) -> tuple[list[Block], list[Block]]:
    """A placed note's coverage by blocks: (the blocks it is judged on, those in no field). It is judged to the
    end of its listed pages, or to its last placed block when that is later. The span may read on past both, into
    what is no longer the note. A heading printed again on a later page ("continued") and the page `headers` are
    not part of its words."""
    last = max((i for i, b in enumerate(span) if b.id in own or b.page <= note["last_page"]), default=-1)
    judged = [b for i, b in enumerate(span[:last + 1]) if b.id not in headers
              and (i == 0 or not (_continued(b.data) or _named(b.data, note)[1]))]
    return judged, [b for b in judged if b.id not in held]


def ranges(blocks: list[Block], among: list[Block]) -> str:
    """Block ids as ranges in reading order, such as p16b0-p18b0, p19b2: a range runs while the blocks
    follow one another in `among`."""
    position = {b.id: i for i, b in enumerate(among)}
    runs: list[list[str]] = []
    last = None
    for b in blocks:
        at = position.get(b.id)
        if runs and at is not None and last is not None and at == last + 1:
            runs[-1].append(b.id)
        else:
            runs.append([b.id])
        last = at
    return ", ".join(r[0] if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in runs)
