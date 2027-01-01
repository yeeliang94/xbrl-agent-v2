"""What a filled mTool workbook says, read without any run.

The app scores a run by reading the workbook through the templates the run
chose, so a statement the run missed, or filed in another layout, never
reached its score. Here the workbook alone decides what should be filled: its
filing information gives the standard, level, unit and dates, and the
statement sheets it has give each layout (mTool includes only the layouts
chosen for that filing). Cells are then found by SSM name with the app's own
reader (`app/scoring/workbook_read.py`), so nothing is read by position.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field, replace
from pathlib import Path

from app.catalog.fields import NOTE_NAMES, run_fields
from app.catalog.lookup import RunFamily
from app.catalog.note_fields import NoteField, family_note_fields
from app.catalog.parser import derive_template_id
from app.catalog.statements import NUMERIC_NOTES, StatementType, numeric_note_path, template_path, variants_for
from app.scoring.workbook_notes import filled_texts
from app.scoring.workbook_read import NothingMatches, WorkbookRead, read_filled_workbook
from app.starting.workbook import _filing_value, facts
from app.workbook.mtool_layout import has_taxonomy_names
from app.workbook.xlsx_cells import WorkbookUnreadable, read_workbook, resolve_sheet_name
from evaluation.cases import Problem
from evaluation.text_match import Unit, html_units

MISSING_FACT = {"standard": "The workbook does not say whether it is MFRS or MPERS.",
                "level": "The workbook does not say whether it is a Company or Group filing.",
                "unit": "The workbook does not say its level of rounding.",
                "year_end": "The workbook does not say its year end."}


# "ABC" typed or left at the start of a note's text, before the note itself (round of 30 December 2026). It is no part
# of any report, so a note that leaves it out is still complete. Only where it cannot be a name: alone in its
# paragraph, before the note's number, or run into the first word. In a table's row it can be a party's name.
_STRAY = re.compile(r"\s*ABC(?=\s*$|\s*\d|[A-Z][a-z])\s*")


def note_units(text: str, company: str) -> list[Unit]:
    """The passages of a note's text in the workbook, without a stray "ABC" in front."""
    units = html_units(text)
    if units and not units[0].row and not company.strip().upper().startswith("ABC") and (stray := _STRAY.match(units[0].text)):
        rest = units[0].text[stray.end():]
        units = [replace(units[0], text=rest), *units[1:]] if rest else units[1:]
    return units


@dataclass
class FilledNote:
    field: NoteField
    cell: str
    units: list[Unit]
    has_picture: bool


@dataclass
class Reference:
    company: str
    standard: str
    level: str
    unit: str
    year_end: str
    first_statements: bool
    layouts: dict[str, str]
    unfilled: list[str]
    family: RunFamily
    figures: WorkbookRead
    note_fields: dict[str, NoteField]
    notes: list[FilledNote] = field(default_factory=list)

    @property
    def policies(self) -> str:
        """Whether the person split the accounting policies by topic: more than one policy field is filled."""
        return "by_topic" if sum(n.field.template == "ACC_POLICIES" for n in self.notes) > 1 else "whole"


def _layouts(conn: sqlite3.Connection, cells: dict, standard: str, level: str) -> dict[StatementType, str]:
    """The layout of each statement the workbook has a sheet for. A workbook holding both layouts of one
    statement is read as the one with typed numbers; both or neither typed is a person's call."""
    found: dict[StatementType, str] = {}
    for statement in StatementType:
        present = {}
        for variant in variants_for(statement, standard):
            if not variant.template_filename:
                continue
            template_id = derive_template_id(template_path(statement, variant.name, level, standard))
            sheets = [r[0] for r in conn.execute("SELECT DISTINCT render_sheet FROM concept_nodes WHERE template_id = ? "
                                                 "AND is_current = 1", (template_id,))]
            here = [s for name in sheets if (s := resolve_sheet_name(name, cells))]
            if here:
                present[variant.name] = sum(kind == "N" for s in here for row in cells[s].values()
                                            for kind, _ in row.values())
        if len(present) > 1:
            most = max(present.values())
            present = {name: n for name, n in present.items() if n == most}
            if len(present) > 1:
                raise Problem(f"The workbook has more than one layout for {statement.value}, and it is not clear which "
                              "one was filed.")
        if present:
            found[statement] = next(iter(present))
    if not found:
        raise Problem("The workbook has none of the five statements.")
    return found


def family_of(standard: str, level: str, first_statements: bool, layouts: dict[str, str]) -> RunFamily:
    """The templates a filing with these facts uses, as `run_family` gives them for a run."""
    std, lvl = standard.lower(), level.lower()
    variants = {StatementType(s): v for s, v in layouts.items()}
    return RunFamily(
        0, std, lvl, first_statements, variants,
        {s: derive_template_id(template_path(s, v, lvl, std)) for s, v in variants.items()},
        {n: derive_template_id(numeric_note_path(n, lvl, std)) for n in NUMERIC_NOTES})


def read(conn: sqlite3.Connection, path: Path) -> Reference:
    """Raises `Problem` for a workbook that cannot be a reference."""
    try:
        _, cells = read_workbook(str(path))
        if not has_taxonomy_names(cells):
            raise Problem("This is not an mTool workbook: it carries no SSM field names.")
        said = facts(cells)
        for name, sentence in MISSING_FACT.items():
            if not said[name]:
                raise Problem(sentence)
        first = "first time" in (_filing_value(
            cells, "DisclosureOfFinancialStatementsPreparationForCurrentSubmission") or "").lower()
        layouts = {s.value: v for s, v in _layouts(conn, cells, said["standard"].lower(), said["level"].lower()).items()}
        family = family_of(said["standard"], said["level"], first, layouts)
        figures = read_filled_workbook(conn, family, str(path))
        note_fields = {f.field_id: f for f in family_note_fields(conn, family)}
        company = _filing_value(cells, "NameOfReportingEntity") or ""
        notes = [FilledNote(f, cell, units, "<img" in text.lower())
                 for f, cell, text in filled_texts(note_fields.values(), str(path))
                 if (units := note_units(text, company)) or "<img" in text.lower()]
    except (WorkbookUnreadable, NothingMatches) as exc:
        raise Problem(str(exc)) from exc
    fields = run_fields(conn, family)
    filled = {fields[k[0]].statement for k, c in figures.cells.items() if c.value is not None and not c.is_formula}
    filled |= {fields[k[0]].statement for k, u in figures.unread.items() if u.holds_value and k[0] in fields}
    names = [*layouts, *NOTE_NAMES.values()]
    return Reference(company, said["standard"], said["level"], said["unit"],
                     said["year_end"], first, layouts, [n for n in names if n not in filled], family, figures,
                     note_fields, notes)
