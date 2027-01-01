"""An amount of the statement saved whole on one line, when its note prints the parts that make it up.

No check sees it, because the total agrees. The agent is told after the save (`after_save`) and once more when it
finishes. Where it still keeps the amount whole, a person is asked (`ask_person`): in the December 2026 runs one
model passed the advice over every time, and both readings then agreed on the wrong field.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Optional, Sequence

from app import db
from app.extraction.compare import settled
from app.extraction.feedback import face_row_of
from app.extraction.outline import LINE, Outline
from app.extraction.state import FiguresDeps
from app.figures import store
from app.figures.redo import confirmed_by_person
from app.figures.store import FigureWrite, Line
from app.figures.sums import fmt_amount
from app.reading.printed import PrintedRow, find_row, printed_rows, stated
from app.review import comments

ACTOR = "note split"
MAX_NAMED = 4


@dataclass(frozen=True)
class Split:
    """The parts a note prints of an amount saved whole on one line."""
    page: int
    parts: str        # as printed: "At 31 December 2021, Office equipment 1 + Renovation 480,120"
    fields: str        # the template's own lines their headings speak of


def _own_lines(outline: Outline, fid: str, printed: str, parts: list[tuple[str, float]]) -> dict[str, str]:
    """The template's lines, beside this one under the same face row, that the parts' headings speak of. This is what
    makes amounts that add up a split: a movement, an ageing, a maturity, a loss allowance and a Group beside its
    Company add up too, and the template has no lines for those. A word of the printed line itself, such as
    "equipment", says nothing about which of its parts a heading is."""
    face, own = face_row_of(outline, fid), _words(printed)
    spoken = set().union(*(_words(heading) for heading, _a in parts)) - own
    return {f.id: f.name for f in outline.fields.values()
            if f.kind == LINE and face_row_of(outline, f.id) == face and spoken & _words(f.name)}


# Words that join a heading together and name no line: "Transferred from" is not "Amount due from a director".
_JOINING = {"amount", "from", "into", "less", "other", "over", "than", "total", "under", "with", "year"}


def _words(text: str) -> set[str]:
    return {w[:-1] if w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z]{4,}", text.lower())} - _JOINING


def _split(outline: Outline, fid: str, printed: str, page: int, row: str, parts: list[tuple[str, float]]) -> Optional[Split]:
    named = _own_lines(outline, fid, printed, parts)
    if not named:
        return None
    said = " + ".join(f"{heading} {fmt_amount(a)}".strip() for heading, a in parts)
    return Split(page, f"{row}, {said}" if row else said, ", ".join(f"{i} {n}" for i, n in list(named.items())[:MAX_NAMED]))


def _anothers(row: PrintedRow, column: int, write: FigureWrite, year: Optional[int]) -> bool:
    """Whether the headings say an amount is the other entity's, or another year's: the Group can print the same
    total as the Company, and one year the same as the next. A merged heading stands over the columns after it. What
    no heading says is not guessed at. The year before is any other than this one: a year end can have changed."""
    named, year_named = stated(row.label)   # a row can say it too: "Group 2025"
    # It then has the last word over what stands above the whole table (from column 0), not over a column's heading.
    whose = [names for at, names in row.whose if at <= column and (at or not named)]
    entity = write.entity_scope.lower()
    if whose and entity not in whose[-1].split() or named and entity not in named.split():
        return True
    dated = year_named or next((y for at, y in reversed(row.dated) if at <= column), 0)
    return bool(year and dated) and (dated == year) != (write.period == "CY")


def _side_by_side(outline: Outline, fid: str, write: FigureWrite, rows: list[tuple[int, PrintedRow]],
                  year: Optional[int]) -> Optional[Split]:
    """A row whose last amount is the value and whose other amounts add up to it."""
    printed, value = write.lines[0].printed_label, abs(write.value)
    for page, row in rows:
        *cells, last = row.cells or [(0, 0.0)]
        heads = dict(row.columns)
        parts = [(heads.get(column, ""), a) for column, a in cells if a]
        if (len(parts) > 1 and abs(abs(last[1]) - value) < 0.005 and abs(sum(a for _h, a in parts) - last[1]) < 0.005
                and not _anothers(row, last[0], write, year)):
            if found := _split(outline, fid, printed, page, row.label or "a total", parts):
                return found
    return None


def _down_the_page(outline: Outline, fid: str, write: FigureWrite, rows: list[tuple[int, PrintedRow]],
                   year: Optional[int]) -> Optional[Split]:
    """Rows above a total of the value that add up to it. The column's heading goes with them, for whoever reads it."""
    printed, value = write.lines[0].printed_label, abs(write.value)
    for at, (page, total) in enumerate(rows):
        for column, amount in total.cells:
            if abs(abs(amount) - value) >= 0.005 or _anothers(total, column, write, year):
                continue
            parts, summed = [], 0.0
            for other, row in reversed(rows[:at]):
                if (other, row.table, row.whose, row.dated) != (page, total.table, total.whose, total.dated):
                    break
                if here := dict(row.cells).get(column):
                    parts.insert(0, (row.label, here))
                    summed += here
                if len(parts) > 1 and abs(summed - amount) < 0.005:
                    if found := _split(outline, fid, printed, page, dict(total.columns).get(column, ""), parts):
                        return found
                    break
    return None


def find(outline: Outline, fid: str, write: FigureWrite, note_rows: list[tuple[int, PrintedRow]],
         year: Optional[int] = None) -> Optional[Split]:
    """A line of the statement saved whole on one detail line, when a table of its note (`note_rows`) prints the
    parts that make it up. Why: in a live run (29 December 2026) nearly all of an amount was filed under the class
    that made up RM1 of it, because "no split on the face", with the note's two columns already read. No check sees
    it: the total agrees. `year` is the one the CY figures end in."""
    if outline.fields[fid].kind != LINE or not write.value or len(write.lines or []) != 1 or face_row_of(outline, fid) is None:
        return None
    return _side_by_side(outline, fid, write, note_rows, year) or _down_the_page(outline, fid, write, note_rows, year)


def point(outline: Outline, fid: str, write: FigureWrite, found: Split) -> str:
    """The split as advice to the agent."""
    return (f"{fid} {outline.fields[fid].name} holds the whole {fmt_amount(abs(write.value or 0))} of "
            f"{write.lines[0].printed_label!r}, but page {found.page} prints what makes it up: {found.parts}. The template has "
            f"lines that may fit them: {found.fields}. Save each "
            "part, for both years, on the line that covers it. A part no line is named for goes on the group's 'other' "
            "line, not on a line named for something else. Keep the amount whole only when one line's name covers "
            "every part.")


def question(outline: Outline, fid: str, found: Split) -> str:
    """The split as a question for a person, when the agent kept the amount whole."""
    return (f"This amount is filed whole in \"{outline.person_name(outline.fields[fid])}\", but page {found.page} prints "
            f"what makes it up: {found.parts}. Check whether each part needs its own line.")


def _cited(deps: FiguresDeps, fid: str, write: FigureWrite, faces: dict[int, list[PrintedRow]]) -> Optional[Split]:
    """The split printed in the note this line of the statement cites. A line saved from a note is already a part of
    its face line, and another account's note can print the same amount. `faces` keeps each page's rows once read."""
    lines = write.lines or []
    if not lines or not {n.page for n in lines} <= set(deps.statement_pages):
        return None
    page = lines[0].page
    if page not in faces:
        faces[page] = printed_rows(deps.contents.get(page) or {}, restore_commas=True)
    face = find_row(faces[page], lines[0].printed_label, [write.value])
    return find(deps.outline, fid, write, deps.note_rows(face.note), deps.year) if face else None


def after_save(deps: FiguresDeps, planned: list[tuple[str, str, FigureWrite]], saved: set[tuple[str, str]]
               ) -> list[tuple[str, str]]:
    """(field, advice) for each line just saved whole that its note splits. One year is enough to look."""
    out: dict[str, str] = {}
    faces: dict[int, list[PrintedRow]] = {}
    for fid, period, write in planned:
        if (fid, period) in saved and fid not in out and (found := _cited(deps, fid, write, faces)):
            out[fid] = point(deps.outline, fid, write, found)
    return list(out.items())


def still_whole(deps: FiguresDeps) -> dict[str, tuple[FigureWrite, Split]]:
    """The agent's figures as they stand now that their note splits, by field. What a person settled is left alone."""
    out: dict[str, tuple[FigureWrite, Split]] = {}
    faces: dict[int, list[PrintedRow]] = {}
    with db.connect() as conn:
        rows = store.run_figures(conn, deps.run_id)
        confirmed = confirmed_by_person(conn, deps.run_id)
    for r in rows:
        f = deps.outline.for_uuid(r["concept_uuid"])
        if (r["entity_scope"] != deps.entity or r["dimension_key"] or r["value"] is None or not deps.owns(f) or f.id in out
                or settled(r) or r["id"] in confirmed or (r["concept_uuid"], r["period"]) in deps.kept_by_person):
            continue
        write = FigureWrite(r["concept_uuid"], r["period"], deps.entity, r["value"],
                            [Line(n["printed_label"], n["page"], n["amount"]) for n in r["lines"]])
        if found := _cited(deps, f.id, write, faces):
            out[f.id] = (write, found)
    return out


def ask_again(deps: FiguresDeps, unresolved: Sequence[str]) -> list[str]:
    """The advice once more, at the finish, on each line still whole that the agent has not explained. Once only: it
    may be right to keep it whole, so this never holds a filing up."""
    out = []
    said = " ".join(unresolved).lower()
    for fid, (write, found) in still_whole(deps).items():
        f = deps.outline.fields[fid]   # the agent is asked to name a field to people by its label, not its id
        explained = any(re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", said)
                        for n in (fid, f.name, deps.outline.person_name(f)))
        if fid not in deps.asked_whole and not explained:
            deps.asked_whole.add(fid)
            out.append(point(deps.outline, fid, write, found) + " If one line does cover every part, finish again "
                       "as it is.")
    return out


def ask_person(conn: sqlite3.Connection, deps: FiguresDeps, statements: tuple[str, ...],
               whole: dict[str, tuple[FigureWrite, Split]]) -> None:
    """A comment on each line still held whole, in place of those an earlier attempt left on these statements."""
    comments.close_own(conn, deps.run_id, ACTOR, deps.entity, statements)
    for fid, (_write, found) in whole.items():
        f = deps.outline.fields[fid]
        if f.statement in statements:
            comments.add_agent_comment(conn, deps.run_id, ACTOR, {
                "kind": "line", "statement": f.statement, "concept_uuid": f.concept_uuid, "period": None,
                "entity_scope": deps.entity, "dimension_key": ""},
                question(deps.outline, fid, found)[:comments.MAX_TEXT])
