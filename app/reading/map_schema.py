"""The document map the Reader saves (docs/api-contract.md, "Reading").

The shapes here are what the save tool accepts. Checks that need the
document itself (pages that exist, layouts the standard allows) live in
`map_checks.py`, so each refusal is one plain sentence about this document.
The layouts themselves come from `app/catalog/statements.VARIANTS`.
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.catalog.statements import printed_layouts
from app.reading.content import clean_text

STATEMENTS = ("SOFP", "SOPL", "SOCI", "SOCF", "SOCIE")
STATEMENT_NAMES = {"SOFP": "Financial position", "SOPL": "Profit or loss", "SOCI": "Comprehensive income",
                   "SOCF": "Cash flows", "SOCIE": "Changes in equity"}


def statement_name(statement: str, layout: Optional[str] = None) -> str:
    """The short name, by layout where the layout renames it: MPERS's SoRE files in SOCIE's place."""
    return "Retained earnings" if (statement, layout) == ("SOCIE", "SoRE") else STATEMENT_NAMES[statement]


# Every layout a statement can have, as the save checks it (`map_checks.problems`), so the first save can be right.
LAYOUTS = "; ".join(f"{s}: {' or '.join(printed_layouts(s))}" for s in STATEMENTS)
SectionKind = Literal["directors_report", "statement_by_directors", "statutory_declaration", "auditors_report"]


def _text(v: Optional[str]) -> Optional[str]:
    return clean_text(v) if isinstance(v, str) else v


class Finding(BaseModel):
    value: Optional[str] = Field(description="The answer, or null when the document does not show it.")
    pages: list[int] = Field(default_factory=list, description="PDF page numbers it was read from, never folios.")
    reason: str = Field(description="One sentence: what on the page shows it.")
    unsure: bool = Field(default=False, description="True when the page does not settle it; the reason says why.")

    _clean = field_validator("value", "reason")(_text)


class StatementFinding(BaseModel):
    statement: Literal["SOFP", "SOPL", "SOCI", "SOCF", "SOCIE"]
    found: bool = Field(description="False when the statement is not printed in the document.")
    pages: list[int] = Field(default_factory=list, description="PDF page numbers of the statement, never folios.")
    title: str = Field(default="", description="The statement's title as printed.")
    layout: Optional[str] = Field(default=None, description=(
        f"The layout, by its code: {LAYOUTS} (SoRE, retained earnings, only under MPERS). Null when not printed."))
    reason: str = Field(description="One sentence: what on the page decides the layout, or why it is not printed.")
    unsure: bool = Field(default=False, description="True when the page does not show enough to decide; the reason says what is missing.")

    _clean = field_validator("title", "reason")(_text)


class SubNote(BaseModel):
    number: str = ""
    title: str
    page: int

    _clean = field_validator("number", "title")(_text)


class Note(BaseModel):
    number: str = Field(description="As printed, or empty when it cannot be read on the scan.")
    title: str
    first_page: int = Field(description="PDF page of the note's heading.")
    last_page: int = Field(description="PDF page of the note's last line.")
    sub_notes: list[SubNote] = Field(default_factory=list)

    _clean = field_validator("number", "title")(_text)


class Section(BaseModel):
    kind: SectionKind
    title: str = ""
    first_page: int
    last_page: int

    _clean = field_validator("title")(_text)


class NoteGap(BaseModel):
    note: str = Field(description="The note number that is not in the list.")
    reason: str = Field(description="Why it is absent, for example the document skips the number.")

    _clean = field_validator("note", "reason")(_text)


class LonePage(BaseModel):
    page: int = Field(description="PDF page number.")
    reason: str = Field(description="What the page is, and why it belongs to no statement, note or section.")


class DocumentMap(BaseModel):
    company: Finding
    year_end: Finding = Field(description="value as YYYY-MM-DD.")
    standard: Finding = Field(description="value MFRS, MPERS or unknown.")
    level: Finding = Field(description="value Company or Group.")
    unit: Finding = Field(description="value RM, RM'000 or RM'000,000 (millions), as the statements' column "
                                      "headings print it.")
    first_statements: Optional[Finding] = Field(
        default=None, description="value yes when no statement prints figures for a prior year, so these look "
                                  "like the company's first financial statements; otherwise no. The reason says "
                                  "what on the pages shows it.")
    statements: list[StatementFinding] = Field(description="All five statements, each once.")
    notes: list[Note] = Field(default_factory=list)
    other_sections: list[Section] = Field(default_factory=list)
    note_gaps: list[NoteGap] = Field(default_factory=list,
                                     description="Note numbers missing from the list, each with the reason.")
    lone_pages: list[LonePage] = Field(default_factory=list, description=(
        "Pages after the first section that belong to no statement, note or section, each with what it is."))


class MapCorrection(BaseModel):
    """What to change in the map last given to save_map or correct_map; everything left out stays."""
    company: Optional[Finding] = None
    year_end: Optional[Finding] = None
    standard: Optional[Finding] = None
    level: Optional[Finding] = None
    unit: Optional[Finding] = None
    first_statements: Optional[Finding] = None
    statements: list[StatementFinding] = Field(default_factory=list, description=(
        "Each statement to replace, whole."))
    notes: list[Note] = Field(default_factory=list, description=(
        "Notes to add, or to replace whole: a note with the number (or, with no number, the title) of a listed "
        "one replaces it."))
    remove_notes: list[str] = Field(default_factory=list, description=(
        "Notes to take off the list, by number, or by title for a note with no number."))
    other_sections: Optional[list[Section]] = Field(default=None, description="The whole list, when it changes.")
    note_gaps: list[NoteGap] = Field(default_factory=list, description="Reasons to add, one per missing number.")
    lone_pages: list[LonePage] = Field(default_factory=list, description="Reasons to add, one per page.")

    def applied_to(self, doc_map: DocumentMap) -> DocumentMap:
        """The corrected map, as a new one."""
        out = doc_map.model_copy(deep=True)
        for name in ("company", "year_end", "standard", "level", "unit", "first_statements", "other_sections"):
            if getattr(self, name) is not None:
                setattr(out, name, getattr(self, name))
        changed = {s.statement: s for s in self.statements}
        out.statements = [changed.pop(s.statement, s) for s in out.statements] + list(changed.values())

        def key(number: str, title: str = "") -> str:
            return " ".join((number or title).lower().split()).rstrip(".")
        gone = {key(n) for n in self.remove_notes}
        notes = {key(n.number, n.title): n for n in self.notes}
        kept = [n for n in out.notes if key(n.number, n.title) not in gone]
        merged = [notes.pop(key(n.number, n.title), n) for n in kept] + list(notes.values())
        out.notes = sorted(merged, key=lambda n: (n.first_page, [int(d) for d in re.findall(r"\d+", n.number or "")])
                           ) if notes else merged
        gaps = {key(g.note): g for g in [*out.note_gaps, *self.note_gaps]}
        out.note_gaps = list(gaps.values())
        out.lone_pages = list({p.page: p for p in [*out.lone_pages, *self.lone_pages]}.values())
        return out
