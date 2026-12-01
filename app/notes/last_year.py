"""What the notes agent is told about last year and the person's choice for the accounting policies note.

Why (owner, 1 December 2026): when last year's workbook is attached, how last year's filing placed each note
is the best guidance there is for this year, as last year's fields already are for the figures agent
(`app/extraction/instructions.STARTING`). The workbook's filled note fields are read with the same reader
that scores a person's workbook (`app/scoring/workbook_notes.read_filled_notes`), so a field is found by its
SSM name exactly as the fill finds it. Only each field's short lines (headings, numbered titles) are shown:
they say which note sits where, and last year's wording is never copied.

The accounting policies note is placed whole, by topic, or as last year, as the person chose at setup: firms
differ, and no general principle settles it (docs/reviews/agent-instructions-review.md, decision 2).
"""
from __future__ import annotations

import logging
import sqlite3

from app.catalog.note_fields import run_note_fields
from app.scoring.workbook_notes import read_filled_notes
from app.starting import store as starting
from app.workbook.xlsx_cells import WorkbookUnreadable

logger = logging.getLogger(__name__)

LINES_PER_FIELD = 3
LINE_CHARS = 120

POLICIES = {
    "whole": ("The person chose at setup to place the accounting policies note whole: put all of it in the field "
              "for the policies as a whole, even where topic fields exist."),
    "by_topic": ("The person chose at setup to split the accounting policies note by topic: put each policy in the "
                 "topic field whose meaning covers it, at the note's own sub-sections. The opening paragraphs and "
                 "any policy with no topic field of its own go in the field for the policies as a whole."),
    "as_last_year": ("The person chose at setup to place the accounting policies note as last year's workbook did. "
                     "Where last year put the policies in topic fields, split this year's note the same way into "
                     "the same fields; where it put them in the field for the policies as a whole, place this "
                     "year's note whole there. A policy new this year goes where last year's pattern would put "
                     "it. If last year's workbook shows no accounting policies, place the note whole."),
}


def policies_choice(conn: sqlite3.Connection, run_id: int) -> str:
    row = conn.execute("SELECT policies FROM run_setup WHERE run_id = ?", (run_id,)).fetchone()
    return row["policies"] if row and row["policies"] in POLICIES else "whole"


def _short(line: str) -> str:
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS - 1] + "…"


def placements(conn: sqlite3.Connection, run_id: int) -> str:
    """Last year's note fields that hold text, one line each with the field and its first short lines, or ''
    when the run has no starting workbook. A workbook whose notes cannot be read says so in one line."""
    path = starting.path_of(conn, run_id)
    if path is None:
        return ""
    try:
        found = read_filled_notes(conn, run_id, str(path))
    except WorkbookUnreadable:
        logger.warning("Run %s: the starting workbook's notes could not be read.", run_id)
        return "The notes in last year's workbook could not be read, so there is no placement to follow."
    if not found:
        return "Last year's workbook holds no notes in these templates."
    fields = {f.field_id: f for f in run_note_fields(conn, run_id)}
    out = []
    for note in found:
        field = fields.get(note.field_id)
        if field is None:
            continue
        shown = "; ".join(_short(line) for line in note.lines[:LINES_PER_FIELD]) or "(text with no short lines)"
        out.append(f"- {field.label} ({field.template_name}, {note.field_id}): {shown}")
    return "\n".join(out)


GUIDE = ("How last year's workbook placed its notes: each filled note field, with the first short lines of its "
         "text. Last year's filing is the best guide to where this company's notes belong: put each note where "
         "last year put the same note, unless this year's note has changed in nature or a field's meaning plainly "
         "fits it better, and then say why. These lines only say where a note sat; copy this year's words from "
         "this year's report:")
