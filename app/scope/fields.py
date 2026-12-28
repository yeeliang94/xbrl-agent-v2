"""What "scope" is: the fields of a run's setup a question may be about, the
values each may take, the words a choice shows, and the setup screen's question cards.

Scope is what setup holds: the standard, the level, the year end, the unit,
and each statement's layout or whether it is printed. Every other doubt is
settled by the agent and shown for review (decision record 3, item 1).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from typing import Mapping, Optional

from app.catalog.statements import NOT_PREPARED, StatementType, layout_label, printed_layouts
from app.reading.map_schema import STATEMENTS
from app.runs import units

FIELDS = ("standard", "level", "year_end", "unit", "layout")
# A run-time question's "not printed" choice: the same name setup uses for a statement not printed.
NOT_PRINTED = NOT_PREPARED
STANDARDS = ("MFRS", "MPERS")
LEVELS = ("Company", "Group")
UNITS = units.UNITS
# What the agents and the questions call each statement.
STATEMENT_WORDS = {"SOFP": "statement of financial position", "SOPL": "statement of profit or loss",
                   "SOCI": "statement of comprehensive income", "SOCF": "statement of cash flows",
                   "SOCIE": "statement of changes in equity"}
# The one layout that changes a statement's name: MPERS's statement of retained earnings files in SOCIE's place.
LAYOUT_WORDS = {("SOCIE", "SoRE"): "statement of retained earnings"}
# The order the figures agent fills them in and names them.
ORDER = ("SOFP", "SOPL", "SOCI", "SOCIE", "SOCF")
# A setup change to one of these refiles every statement; a layout change refiles one.
WHOLE_RUN = ("standard", "level", "year_end", "unit")


def statement_words(statement: str, layout: Optional[str] = None) -> str:
    """One statement as a person names it, by its layout where the layout renames it (SoRE)."""
    code = getattr(statement, "value", statement)
    return LAYOUT_WORDS.get((code, layout or ""), STATEMENT_WORDS.get(code, code))


def names_of(statements, layouts: Optional[Mapping] = None) -> str:
    """Statements as a person names them: "statement of financial position and statement of cash flows".
    `layouts` maps a statement to its layout (a run family's `variants`), so SoRE is named as printed."""
    layouts = {getattr(k, "value", k): v for k, v in (layouts or {}).items()}
    words = [statement_words(s, layouts.get(getattr(s, "value", s))) for s in statements]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def field_words(field: str, statement: Optional[str] = None) -> str:
    if field == "layout":
        return f"the layout of the {STATEMENT_WORDS.get(statement or '', 'statement')}"
    return {"standard": "the standard", "level": "the level", "year_end": "the year end",
            "unit": "the unit"}[field]


def values(field: str, statement: Optional[str] = None) -> Optional[tuple[str, ...]]:
    """The values a field may take, or None for a date (the year end)."""
    if field == "standard":
        return STANDARDS
    if field == "level":
        return LEVELS
    if field == "unit":
        return UNITS
    if field == "layout":
        return (*printed_layouts(StatementType(statement)), NOT_PRINTED)
    return None


def valid(field: str, value: str, statement: Optional[str] = None) -> bool:
    allowed = values(field, statement)
    if allowed is not None:
        return value in allowed
    try:
        return len(value) == 10 and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def label(field: str, value: str, statement: Optional[str] = None) -> str:
    if field == "unit":
        return units.unit_words(value)
    if field == "layout":
        return "Not printed" if value == NOT_PRINTED else layout_label(StatementType(statement), value)
    return value


# One fixed query per setup field, so no part of a query is built from a value.
_SETUP_QUERIES = {
    "standard": "SELECT standard FROM runs WHERE id = ?",
    "level": "SELECT level FROM runs WHERE id = ?",
    "unit": "SELECT unit FROM run_setup WHERE run_id = ?",
    "year_end": "SELECT year_end FROM run_setup WHERE run_id = ?",
}


STALE_SETUP = "The run's setup changed while you were working, so this was not saved. Stop now."


def setup_changed(conn: sqlite3.Connection, run_id: int, version: Optional[int]) -> bool:
    """Check inside the write transaction so a scope answer cannot interleave with a figure change."""
    return version is not None and setup_version(conn, run_id) != version


def setup_version(conn: sqlite3.Connection, run_id: int) -> int:
    """Current version of the run's confirmed setup; bumped whenever a scope answer changes it."""
    row = conn.execute("SELECT version FROM run_setup WHERE run_id = ?", (run_id,)).fetchone()
    return int(row["version"]) if row is not None and row["version"] is not None else 1


def last_change(conn: sqlite3.Connection, run_id: int) -> int:
    """The run's last event that changed its setup or answered a question: what every agent's work rests on."""
    return int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM events WHERE run_id = ? AND kind IN "
                            "('setup_changed', 'answered')", (run_id,)).fetchone()[0])


def setup_value(conn: sqlite3.Connection, run_id: int, field: str, statement: Optional[str] = None) -> str:
    """The run's confirmed value for a field, as a question's choice holds it."""
    if field in _SETUP_QUERIES:
        row = conn.execute(_SETUP_QUERIES[field], (run_id,)).fetchone()
        return (row[0] if row else None) or ""
    row = conn.execute("SELECT variant, included FROM run_statements WHERE run_id = ? AND statement = ?",
                       (run_id, statement)).fetchone()
    if row is None or not row["included"] or row["variant"] == NOT_PREPARED:
        return NOT_PRINTED
    return row["variant"]


def setup_questions(setup: dict) -> list[dict]:
    """The setup screen's question cards. A card is only for something
    critical the person must answer, that the setup form itself cannot hold,
    such as accounts in a currency other than RM (owner, 1 December 2026). An unsure
    standard, level, unit, layout or reporting period is not asked: the
    Reader's likelier answer fills the form, the field shows "Check" with
    the Reader's reason, and the person changes it there if it is wrong.
    Nothing the Reader records today falls outside the form, so the list is
    empty until such a finding exists."""
    return []


def current_setup(conn: sqlite3.Connection, run_id: int) -> dict:
    """The confirmed setup as a `ConfirmedSetup` body, so a change can go
    through the same check as confirming the setup."""
    run = conn.execute("SELECT r.standard, r.level, c.name AS company, s.unit, s.year_end, s.notes_included, "
                       "s.first_statements "
                       "FROM runs r LEFT JOIN companies c ON c.id = r.company_id "
                       "LEFT JOIN run_setup s ON s.run_id = r.id WHERE r.id = ?", (run_id,)).fetchone()
    rows = {r["statement"]: r for r in conn.execute(
        "SELECT statement, variant, included, pages_json FROM run_statements WHERE run_id = ?", (run_id,))}
    statements = []
    for statement in STATEMENTS:
        r = rows.get(statement)
        statements.append({"statement": statement, "layout": r["variant"] if r else NOT_PREPARED,
                           "included": bool(r and r["included"]),
                           "pages": json.loads(r["pages_json"]) if r else []})
    notes = [{"number": n["number"], "title": n["title"], "first_page": n["first_page"],
              "last_page": n["last_page"]} for n in conn.execute(
        "SELECT number, title, first_page, last_page FROM run_notes WHERE run_id = ? ORDER BY position", (run_id,))]
    return {"company": run["company"], "year_end": run["year_end"], "standard": run["standard"],
            "level": run["level"], "unit": run["unit"], "statements": statements,
            "notes_included": bool(run["notes_included"]), "notes": notes,
            "first_statements": bool(run["first_statements"])}
