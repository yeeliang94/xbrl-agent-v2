"""The lines a page prints, read from its transcription: what "As printed" shows.

A figure keeps the label the agent gave its printed line and the page, but
not where on the page the line sits nor the heading the report prints it
under (live run, 30 November 2026: the As printed view sorted one page's
lines by label and repeated the template's sections). This module reads the
page's tables in order, so a saved line can be placed back on its printed row:
its position, its own wording and the report's heading above it.

Labels are matched as coverage matches them, tolerant of small differences.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable, Optional

from app.reading.amounts import amount_key
from app.reading.content import table_cells

_DASH = {"-", "–", "—", "nil"}
_YEAR = re.compile(r"^(19\d\d|20\d\d|2100)$")   # a column heading such as 2021, not an amount

_YEARS = re.compile(r"\b(?:19|20)\d\d\b")      # the year in a column heading such as "2025 RM"
_ENTITY = re.compile(r"\b(?:group|company)\b", re.I)   # whose column a heading such as "The Group" says it is


@dataclass(frozen=True)
class PrintedRow:
    label: str                      # as printed; "" for a total printed with no label
    order: int                      # its position on the page, top first
    heading: str                    # the report's heading the row sits under, or ""
    amounts: tuple[float, ...]      # the amounts printed on the row; a dash is 0
    cells: tuple[tuple[int, float], ...] = ()   # the same amounts by table column, with the sign printed
    table: int = 0                  # which table of the page it is in; two tables can have different columns
    years: tuple[str, ...] = ()     # the years its table's columns are headed with, left to right
    entities: tuple[str, ...] = ()  # "group" and "company" as its table's columns are headed, left to right
    note: str = ""                  # what its note column prints, such as "3" or "3(a)"
    columns: tuple[tuple[int, str], ...] = ()   # its table's column headings, by table column
    whose: tuple[tuple[int, str], ...] = ()     # "group" and "company" as headed, each from its table column on
    dated: tuple[tuple[int, int], ...] = ()     # the years as headed, likewise


# What a heading or a balance's label may say beside whose and which year's it is: a date, a unit, "balance at".
_BESIDE = set("the and rm myr at as on balance balances net carrying book amount amounts value continued cont d restated "
              "audited st th january february march april may june july august september october november december "
              "jan feb mar apr jun jul aug sep sept oct nov dec".split())
_NEW_YEAR = re.compile(r"\b(?:1(?:st)?\s+jan(?:uary)?|0?1[./-]0?1)[\s,./-]*(?=(?:19|20)\d\d\b)", re.I)


def stated(text: str) -> tuple[str, int]:
    """Whose figures ("group", "company" or both) and which year's a heading says they are, ("", 0) when it says
    anything else: "Group companies" and "Deposits maturing in 2027" are kinds of balance. An opening balance at
    1 January is the year before's."""
    words = set(re.findall(r"[a-z]+", re.sub(r"^\s*\(?[a-z]{1,3}[).]\s+", "", text.lower()))) - _BESIDE
    if not words <= {"group", "company"}:
        return "", 0
    years = set(_YEARS.findall(text))
    return " ".join(sorted(words)), int(years.pop()) - bool(_NEW_YEAR.search(text)) if len(years) == 1 else 0


def _restated(at: dict, said: dict) -> dict:
    """What the headings say from each column on, after a further heading row: one at the row's start is for every column.
    With others beside it, the row lacks its blank first cell and does not say which column each is over."""
    if not said or 0 in said and len(said) > 1:
        return {} if said else at
    return said if 0 in said or 0 not in at else {0: at[0], **said}


def normalise(label: str) -> str:
    text = re.sub(r"\(?\bnote\s*\d+[a-z]?\)?", " ", label.lower())
    text = re.sub(r"^[\s(]*([ivx]+|[a-z]|\d+)[).]\s+", "", text)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def same_line(a: str, b: str) -> bool:
    x, y = normalise(a), normalise(b)
    if not x or not y:
        return False
    if x == y or (min(len(x), len(y)) >= 6 and (x in y or y in x)):
        return True
    return SequenceMatcher(None, x, y).ratio() >= 0.8


def _amount_key(text: str) -> Optional[str]:
    """The amount's key as page search reads it (`app/reading/amounts.py`). A bracket may stand alone,
    since a table can split "(1,234" and ")" over two cells. Spaces between digits are never closed up:
    "12, 13" is two note references and "2021 2020" two column headings, not one amount."""
    return amount_key(re.sub(r"^\(\s*|\s*\)$", "", text.strip()))


def is_amount(text: str) -> bool:
    t = text.strip()
    return bool(t) and not _YEAR.match(t) and (t.lower() in _DASH or _amount_key(t) is not None)


def _value(text: str) -> float:
    """The amount's size; the sign is left to the field."""
    key = _amount_key(text) if text.strip().lower() not in _DASH else None
    return float(key) if key else 0.0


def _signed(text: str) -> float:
    """The amount with the sign the page prints: brackets or a leading minus."""
    return -_value(text) if text.strip()[:1] in ("(", "-", "–", "−") else _value(text)


_GROUPED = re.compile(r"\d,\d{3}(?!\d)")
_POINTED = re.compile(r"[(\s-]*[1-9]\d{0,2}(?:[.,]\d{3})+[\s)]*")


def _commas(rows: list[list[tuple[int, str]]]) -> list[list[tuple[int, str]]]:
    """The table with its thousands commas put back where a scan shows a full stop: 480.120 in a table that prints
    1,204,300. Read as 480 and a bit, such an amount matched nothing, and its note was taken for one with no split
    (30 December 2026)."""
    if not any(_GROUPED.search(c) for row in rows for i, c in row if i):
        return rows
    return [[(i, c.replace(".", ",") if i and _POINTED.fullmatch(c) else c) for i, c in row] for row in rows]


def printed_rows(content: dict, restore_commas: bool = False) -> list[PrintedRow]:
    """Each table row of the page with at least one amount, top first, with the heading above it: the
    nearest label-only row of its table, else (off a statement page) the nearest heading block above the
    table, else the page's title. `restore_commas` is for a caller that then proves the amounts add up: a true
    decimal, such as earnings per share of 1.250, looks the same as a badly scanned comma."""
    out: list[PrintedRow] = []
    table = -1
    # A statement page's title names the statement, not a section of it: its sections are its own rows.
    statement = (content or {}).get("kind") == "statement"
    block_heading = "" if statement else (content or {}).get("title", "")
    section = ("", 0)   # whose figures, and which year's, the headings above the tables say they are
    for block in (content or {}).get("blocks", []):
        whose_now, year_now = stated(block.get("text", ""))
        if block.get("type") == "heading" or whose_now or year_now:   # "The Company" can be read as plain text
            section = (whose_now or section[0] if year_now else whose_now, year_now)
        if block.get("type") == "heading":
            block_heading = "" if statement else block.get("text", "")
            continue
        rows = table_cells(block)
        rows = _commas(rows) if restore_commas else rows
        table += 1
        years: tuple[str, ...] = ()
        entities: tuple[str, ...] = ()
        notes = {i for row in rows for i, cell in row if cell.strip().lower().startswith("note")}
        heading = block_heading
        columns: dict[int, str] = {}
        whose_at, dated_at = ({0: said} if said else {} for said in section)
        first = len(out)
        for row in rows:
            if not row:
                continue
            label = " ".join(row[0][1].split())
            found = [(i, c) for i, c in row[1:] if i not in notes and is_amount(c)]
            amounts = [c for _i, c in found]
            if not amounts:
                # A heading can take several rows; under a merged first cell, a row's first text is a column's.
                for i, c in row if len(out) == first else ():
                    if i:
                        columns[i] = " ".join(f"{columns.get(i, '')} {c}".split())
                named = tuple(m[0] for _i, c in row[1:] if len(m := _YEARS.findall(c)) == 1)
                years = named if len(named) > len(years) else years
                whose = tuple(m[0].lower() for _i, c in row[1:] if len(m := _ENTITY.findall(c)) == 1)
                # "Group 2025 | Group 2024 | Company 2025 | ..." is the order "Group | Company" of a merged heading.
                whose = tuple(w for i, w in enumerate(whose) if not i or w != whose[i - 1])
                entities = whose if len(whose) > len(entities) else entities
                said = {i: stated(c) for i, c in row}
                whose_at = _restated(whose_at, {i: w for i, (w, _y) in said.items() if w})
                dated_at = _restated(dated_at, {i: y for i, (_w, y) in said.items() if y})
                if label:
                    heading = label
                continue
            out.append(PrintedRow(label, len(out), heading, tuple(_value(a) for a in amounts),
                                  tuple((i, _signed(c) or 0.0) for i, c in found), table, years, entities,
                                  " ".join(c.strip() for i, c in row[1:] if i in notes),
                                  tuple((i, c) for i, c in columns.items() if c),
                                  tuple(whose_at.items()), tuple(dated_at.items())))
    return out


def holds(row: PrintedRow, amount: Optional[float]) -> bool:
    """Whether the row prints this amount, either sign."""
    return amount is not None and any(abs(abs(p) - abs(amount)) < 0.005 for p in row.amounts)


def only_row_holding(rows: Iterable[PrintedRow], amounts: Iterable[Optional[float]]) -> Optional[PrintedRow]:
    """The one row that prints every one of these amounts, nil left out; None when no row or several do."""
    wanted = [a for a in amounts if a]
    found = [row for row in rows if wanted and all(holds(row, a) for a in wanted)]
    return found[0] if len(found) == 1 else None


def find_row(rows: Iterable[PrintedRow], label: str, amounts: Iterable[Optional[float]]) -> Optional[PrintedRow]:
    """The printed row a saved line stands for: its label matches and, when several do, the one printing
    most of its amounts (each year's). A row printed with exactly the saved words wins over one that only
    contains them, whatever the amounts, so a wrong amount never moves a line under another line's name
    ("Current assets" is not "Non-current assets"). A row whose words only resemble the saved ones must also
    print one of its amounts: "Changes in working capital" is not the row "Operating profit before changes in
    working capital" (live run, 1 December 2026). A row printed with no label is found by a non-zero amount
    alone. The sign is left out: the figure keeps the sign its field needs. None when nothing fits."""
    wanted = [abs(a) for a in amounts if a is not None]
    best, best_score = None, None
    for row in rows:
        held = [a for a in wanted if holds(row, a)]
        exact = bool(row.label) and normalise(row.label) == normalise(label)
        # A shared nil proves nothing: "Changes in working capital" is not "Operating profit before changes in
        # working capital" because both print a dash last year (Codex review, 1 December 2026).
        named = exact or (any(held) and same_line(row.label, label))
        if not named and not (not row.label and any(held)):
            continue
        score = (exact, named, len(held))
        if best_score is None or score > best_score:
            best, best_score = row, score
    return best


def locate(rows_of: dict[int, list[PrintedRow]], page: int, label: str, amounts: Iterable[Optional[float]]
           ) -> Optional[tuple[int, PrintedRow]]:
    """The page and printed row a saved line stands for on a statement's pages: by its wording on its own page,
    else by amounts only one row there prints (an equity balance is often named after its column), else on
    another of the pages by both. One answer for coverage and for As printed, so they agree on what is left."""
    amounts = list(amounts)
    here = rows_of.get(page, [])
    row = find_row(here, label, amounts) or only_row_holding(here, amounts)
    if row is not None:
        return page, row
    for other, rows in rows_of.items():
        row = find_row(rows, label, amounts) if other != page else None
        if row is not None and any(holds(row, a) for a in amounts if a):
            return other, row
    return None
