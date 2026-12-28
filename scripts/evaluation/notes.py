"""Score a run's notes: found, in the right field, complete, nothing added, amounts right.

What should be there comes from the case's confirmed list of notes and the
PDF's own text, never from the run or from the person's shortened copy. Where
a note belongs comes from the workbook. A check that cannot be made is None,
"not checked", and never counts as passed.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

from app.catalog.note_fields import NoteField
from app.notes import blocks
from evaluation.cases import Note
from evaluation.pdf_text import Page, as_printed, is_heading, note_units, starts_note
from evaluation.reference import Reference
from evaluation.text_match import Text, Unit, is_figure, is_table_line, look_up, table_units, tokens, words

CHECKS = ("found", "placed", "complete", "nothing_added", "amounts")
COPY = "ISSUED_CAPITAL"        # the share capital note may also sit in the numeric note's text field
MOSTLY = 0.6                   # a workbook field belongs to a note when this share of its words are the note's
REPEAT_WORDS = 8               # a shorter line can honestly appear twice


@dataclass
class Printed:
    """What the PDF and the workbook say about each listed note, worked out once for every filing of a case."""
    headings: list[Note]        # under the titles the report prints
    sources: dict[int, Optional[list[Unit]]]
    everything: Text
    expected: list[set[str]]


@dataclass
class RunNote:
    number: str
    title: str
    field_id: Optional[str]
    units: list[Unit]


def passage_id(unit: Unit) -> str:
    """A passage's name in the settled answers: the same words, however they are spaced."""
    return hashlib.sha256(" ".join(tokens(unit)).encode("utf-8")).hexdigest()[:16]


def body_units(body: blocks.NoteBody) -> list[Unit]:
    out: list[Unit] = []
    for b in body.blocks:
        if b.kind == "table":
            out += table_units([c.text for c in r.cells] for r in b.rows)
        elif b.kind == "list":
            out += [Unit(i.text) for i in b.items]
        else:
            out.append(Unit(b.text))
    return [u for u in out if u.text.strip()]


def run_notes(conn: sqlite3.Connection, run_id: int) -> list[RunNote]:
    """The notes in a field. mTool never gets one that was taken out of its field, so it counts as not filed."""
    return [RunNote(r["note_number"], r["title"], r["node_uuid"], body_units(blocks.parse(json.loads(r["blocks_json"]))))
            for r in conn.execute("SELECT * FROM notes WHERE run_id = ? AND node_uuid IS NOT NULL ORDER BY part, node_uuid, position, id", (run_id,))]


def _number(text: str) -> str:
    return re.sub(r"notes?|[^0-9a-z.]", "", text.lower()).strip(".")


def owners(note: RunNote, listed: list[Note]) -> list[int]:
    """The listed notes a run's note is: by number, by the main number of a sub-note (2.3 is part of 2), by title.
    Several when it gathers a part of each, such as the policies printed inside notes "2, 3, 4"."""
    found = []
    for mine in map(_number, re.split(r"[,;&]|\band\b", note.number)):
        for same in (mine, re.match(r"\d*", mine).group(0)):
            at = next((i for i, n in enumerate(listed) if same and _number(n.number) == same), None)
            if at is not None:
                found.append(at)
                break
    return list(dict.fromkeys(found)) or \
        [i for i, n in enumerate(listed) if words(n.title) and words(n.title) == words(note.title)][:1]


def expected_fields(note: Note, ref: Reference, source: Optional[list[Unit]]) -> set[str]:
    """The workbook fields that hold this note: they print its heading, or most of their words are its words."""
    out, text = set(), Text(source, printed_lines=True) if source else None
    for filled in ref.notes:
        titled = any(starts_note(u.text, note) for u in filled.units) or \
            bool(filled.units) and words(filled.units[0].text) == words(note.title)
        size = sum(len(tokens(u)) for u in filled.units)
        if not titled and text and size >= REPEAT_WORDS:
            held = sum(len(tokens(u)) for u, look in zip(filled.units, look_up(filled.units, text)) if look.held)
            titled = held / size >= MOSTLY
        if titled:
            out.add(filled.field.field_id)
    return out


def prepare(ref: Reference, listed: list[Note], pages: list[Page]) -> Printed:
    sources = note_units(pages, listed)
    everything = Text([Unit(line, page=p.number) for p in pages for line in p.lines], printed_lines=True)
    return Printed(as_printed(pages, listed), sources, everything, [expected_fields(n, ref, sources[i]) for i, n in enumerate(listed)])


def _placed(mine: set[str], expected: list[set[str]], refused: list[set[str]], fields: dict[str, NoteField]) -> Optional[bool]:
    copies = {f for f, info in fields.items() if info.template == COPY}
    if not mine or mine in refused:
        return False
    if not expected:
        return None
    return any(mine == e or bool(mine - copies) and mine - copies == e - copies for e in expected)


def _repeated(notes: list[RunNote], source: Optional[list[Unit]], fields: dict[str, NoteField]) -> list[Unit]:
    """Long passages and tables the note holds twice though the report prints them once. The allowed copy is left out."""
    printed = Text(source or ())
    seen: dict[tuple[str, ...], int] = {}
    out: list[Unit] = []
    run: list[Unit] = []       # neighbouring rows seen before: one can honestly appear twice, a table's worth cannot
    kept = [n for n in notes if not (n.field_id in fields and fields[n.field_id].template == COPY)] or notes[:1]
    for unit in (u for n in kept for u in [*n.units, Unit("")]):   # an empty line ends a note's last table
        said = tokens(unit)
        seen[said] = seen.get(said, 0) + 1
        again = bool(said) and seen[said] > max(1, printed.count(said))
        if unit.row and again:
            run.append(unit)
            continue
        if len(run) > 1 and any(is_table_line(u) for u in run):
            out += run
        run = []
        if not unit.row and len(said) >= REPEAT_WORDS and seen[said] == max(1, printed.count(said)) + 1:
            out.append(unit)
    return out


def _has_figures(unit: Unit) -> bool:
    """Whether a passage holds amounts, or a table's years. The date in a sentence is not an amount."""
    said = tokens(unit)
    held = [w.strip("()") for w in said if is_figure(w)]
    if all(re.fullmatch(r"\d{1,2}|(?:19|20)\d\d", w) for w in held) and not unit.row:
        return bool(held) and sum(len(w) > 2 and w.isalpha() for w in said) < 2
    return bool(held)


def _passages(units: Iterable[tuple[Unit, str]]) -> list[dict]:
    return [{"id": passage_id(u), "text": u.text, "page": u.page or None, "why": why} for u, why in units]


def _odd(note: RunNote, its: list[int], listed: list[Note], printed: Printed, settled: dict) -> Optional[list[Unit]]:
    """What the app's note holds that none of its listed notes prints. None when one of them has no text to check
    against. A person's answer about a passage goes before the report."""
    if any(printed.sources[i] is None for i in its):
        return None
    said = {i: settled.get(listed[i].number, {}) for i in its}
    right = {p for s in said.values() for p in s.get("belongs", ())}
    # Ruled out of one note, a passage may still be another's.
    wrong = set.intersection(*(set(s.get("does_not_belong", ())) for s in said.values()))
    names = [n for i in its for n in (listed[i], printed.headings[i])]
    allowed = [u for i in its for u in (Unit(f"{listed[i].number}. {listed[i].title}"), *printed.sources[i])
               if passage_id(u) not in said[i].get("does_not_belong", ())]
    return [u for u, look in zip(note.units, look_up(note.units, Text(allowed, printed_lines=True)))
            if passage_id(u) in wrong or not look.held and passage_id(u) not in right
            and not any(is_heading(u.text, n) for n in names)
            and not (len(its) > 1 and words(u.text) in (words(note.title), words(f"{note.number}. {note.title}")))]   # its own name


def _one(note: Note, listed: list[Note], mine: list[RunNote], gathered: list[RunNote], others: Callable[[], Text],
         source: Optional[list[Unit]], everything: Text, expected: set[str], ref: Reference, said: dict,
         odd: list[Unit], unsure: bool, repeated: list[Unit]) -> dict:
    """One listed note. `said`: what a person settled about it. `odd`: what its text holds that the report does not
    print there. `unsure`: some of its text could not be checked for that."""
    wrong = set(said.get("does_not_belong", ()))
    # An empty list is an answer too: a person said that neither field was right.
    accepted = [set(s) for s in said["fields"]] if "fields" in said else [expected] if expected else []
    refused = [set(s) for s in said.get("wrong_fields", ())]
    placed_in = {n.field_id for n in mine if n.field_id}
    units = [u for n in mine for u in n.units]
    # Text gathered with other notes' counts as kept. It is no sign of where this note was put.
    beside = [u for n in gathered for u in n.units]
    out: dict[str, Any] = {
        "number": note.number, "title": note.title, "page": note.first_page or None, "basis": "pdf" if source else None,
        "fields": sorted(placed_in), "expected": [sorted(s) for s in accepted], "missing": [], "added": [], "kept": None,
        "checks": {"found": bool(units), "placed": None, "complete": None, "nothing_added": None, "amounts": None}}
    checks = out["checks"]
    # What can be measured is settled before looking at what the app filed. Otherwise filing anything at all would take
    # a note that cannot be measured out of the average, and look like a gain.
    needed = source
    if needed is None:   # no text of its own: the person's copy is the only other reading of it
        held = [f for f in ref.notes if f.field.field_id in expected]
        shared = any(starts_note(u.text, n) for f in held for u in f.units for n in listed if n is not note)
        if held and not shared and not any(f.has_picture for f in held):
            needed, out["basis"] = [u for f in held for u in f.units if not starts_note(u.text, note)], "workbook"
    if not units:   # nothing was added, and where it belongs may not be known
        checks["placed"] = False if accepted or refused else None
        if needed is not None:
            checks.update(complete=False, amounts=False)
            out["kept"] = 0.0
        return out
    checks["placed"] = _placed(placed_in, accepted, refused, ref.note_fields)
    if needed is None:
        return out
    text = Text([*units, *beside])
    needed = [u for u in needed if not u.optional and passage_id(u) not in wrong]
    looks = look_up(needed, text)
    lost = [(u, look) for u, look in zip(needed, looks) if not look.held]
    elsewhere = look_up([u for u, _ in lost], others()) if lost else []
    size = sum(len(tokens(u)) for u in needed)
    out["kept"] = round(1 - sum(len(tokens(u)) for u, _ in lost) / size, 4) if size else 1.0
    out["missing"] = _passages((u, "other amounts" if look.changed else "misplaced" if away.held else "lost")
                               for (u, look), away in zip(lost, elsewhere))
    checks["complete"] = not lost
    if source is not None:
        extra = [(u, "from another part of the report" if look.held else "not in the report")
                 for u, look in zip(odd, look_up(odd, everything))]
        extra += [(u, "repeated") for u in repeated if passage_id(u) not in said.get("belongs", ())]
        out["added"] = _passages(extra)
        checks["nothing_added"] = False if extra else None if unsure else True
    wrong_amounts = any(_has_figures(u) for u in [*(u for u, _ in lost), *odd])
    checks["amounts"] = False if wrong_amounts else None if unsure and source is not None else True
    return out


def ready(checks: dict[str, Optional[bool]]) -> Optional[bool]:
    """True only when every check passed. None: nothing failed, but something could not be checked."""
    if any(v is False for v in checks.values()):
        return False
    return None if any(v is None for v in checks.values()) else True


def score(conn: sqlite3.Connection, run_id: Optional[int], ref: Reference, listed: list[Note], printed: Printed,
          settled: Optional[dict] = None) -> dict:
    """The run's notes against the listed ones. `run_id` None: nothing was produced."""
    settled = settled or {}
    mine = run_notes(conn, run_id) if run_id is not None else []
    owned: dict[int, list[RunNote]] = {}
    gathered: dict[int, list[RunNote]] = {}
    unlisted: list[RunNote] = []
    # What a note filed for several listed notes adds is counted once, against the first of them.
    odd: dict[int, list[Unit]] = {}
    unsure: set[int] = set()
    all_its: dict[int, list[int]] = {}      # by the run's note
    for n in mine:
        its = owners(n, listed)
        unlisted += [] if its else [n]
        all_its[id(n)] = its
        if its and (added := _odd(n, its, listed, printed, settled)) is not None:
            odd.setdefault(its[0], []).extend(added)
        else:
            unsure |= set(its)
        for i in its:
            (owned if len(its) == 1 else gathered).setdefault(i, []).append(n)
    for i in set(gathered) - set(owned):   # filed only together with others: that is where it was put
        owned[i] = gathered.pop(i)
    rows, told = [], set()     # `told`: repeats counted already, so text filed for several notes counts once
    for i, note in enumerate(listed):
        its = [*owned.get(i, []), *gathered.get(i, [])]
        around = [u for at in sorted({at for n in its for at in all_its[id(n)]}) for u in printed.sources[at] or ()]
        together = any(len(all_its[id(n)]) > 1 for n in its)
        twice = [u for u in _repeated(its, around, ref.note_fields) if not (together and passage_id(u) in told)]
        told |= {passage_id(u) for u in twice if together}
        rows.append(_one(note, listed, owned.get(i, []), gathered.get(i, []),
                         lambda: Text([u for n in mine if not any(n is x for x in its) for u in n.units]), printed.sources[i],
                         printed.everything, printed.expected[i], ref, settled.get(note.number, {}), odd.get(i, []), i in unsure, twice))
    for r in rows:
        r["ready"] = ready(r["checks"])
    extra = [{"number": _number(n.number), "title": n.title, "fields": [n.field_id] if n.field_id else [],
              "printed": _is_printed(n, printed.everything)} for n in unlisted]
    return {**totals(rows, sum(e["printed"] is False for e in extra)), "not_in_the_list": extra, "rows": rows}


def _is_printed(note: RunNote, everything: Text) -> Optional[bool]:
    """Whether the report prints most of an unlisted note: then the list may be short of it. None for a scan."""
    if not everything.places:
        return None
    looks = look_up(note.units, everything)
    held = sum(len(tokens(u)) for u, look in zip(note.units, looks) if look.held)
    return held >= MOSTLY * sum(len(tokens(u)) for u in note.units)


def totals(rows: list[dict], invented: int) -> dict:
    """Shares over the notes a check could be made for; how many could not is always beside them. A note that is
    neither listed nor printed counts as one with something added, or inventing a note would cost nothing."""
    out: dict[str, Any] = {"listed": len(rows)}
    for name in (*CHECKS, "ready"):
        # Only a note with the PDF's own text can be found ready, so only those are counted: among the others
        # the failures alone would be known, and the share would always read zero.
        values = [(r["ready"] if r["basis"] == "pdf" else None) if name == "ready" else r["checks"][name] for r in rows]
        known = [v for v in values if v is not None]
        if name == "nothing_added" and known:
            known += [False] * invented
        out[name] = round(sum(known) / len(known), 4) if known else None
        out[f"{name}_not_checked"] = sum(v is None for v in values)
    kept = [r["kept"] for r in rows if r["kept"] is not None]
    out["kept"] = round(sum(kept) / len(kept), 4) if kept else None
    return out
